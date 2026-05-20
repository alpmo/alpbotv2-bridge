import os
import asyncio
from slack_sdk.socket_mode.aiohttp import SocketModeClient
from slack_sdk.web.async_client import AsyncWebClient
from aiohttp import web

SLACK_BOT_TOKEN = os.environ["SLACK_BOT_TOKEN"]
SLACK_APP_TOKEN = os.environ["SLACK_APP_TOKEN"]
PORT = int(os.environ.get("PORT", 8080))

messages = []
channel_map = {}
user_map = {}

def is_merchant_channel(name):
    skip = {"alpine-bot","alpine-growth-initiative","general","leads-alpine","alpine-sales-monarchs"}
    return name.startswith("alpine-") and name not in skip

async def get_messages(request):
    since = float(request.rel_url.query.get("since", 0))
    result = [m for m in messages if float(m.get("ts", 0)) > since]
    return web.json_response({"messages": result}, headers={"Access-Control-Allow-Origin": "*"})

async def health(request):
    return web.json_response({"ok": True, "buffered": len(messages), "channels": len(channel_map)})

async def start_web_server():
    app = web.Application()
    app.router.add_get("/messages", get_messages)
    app.router.add_get("/health", health)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", PORT)
    await site.start()
    print(f"✅ Web server running on port {PORT}")

async def start_slack():
    web_client = AsyncWebClient(token=SLACK_BOT_TOKEN)
    
    # Build channel map
    cursor = None
    while True:
        resp = await web_client.conversations_list(
            types="public_channel,private_channel",
            limit=200,
            cursor=cursor
        )
        for ch in resp["channels"]:
            channel_map[ch["id"]] = ch["name"]
        cursor = resp.get("response_metadata", {}).get("next_cursor")
        if not cursor:
            break
    
    merchant_count = sum(1 for n in channel_map.values() if is_merchant_channel(n))
    print(f"✅ Watching {merchant_count} merchant channels")

    socket_client = SocketModeClient(
        app_token=SLACK_APP_TOKEN,
        web_client=web_client
    )

    async def handle(client, req):
        from slack_sdk.socket_mode.response import SocketModeResponse
        await client.send_socket_mode_response(
            SocketModeResponse(envelope_id=req.envelope_id)
        )
        
        event = req.payload.get("event", {})
        if event.get("type") != "message":
            return
        if event.get("subtype") or event.get("bot_id"):
            return

        channel_id = event.get("channel", "")
        channel_name = channel_map.get(channel_id, "")
        
        if not is_merchant_channel(channel_name):
            return

        user_id = event.get("user", "")
        text = event.get("text", "").strip()
        
        if not text:
            return

        if user_id not in user_map:
            try:
                u = await web_client.users_info(user=user_id)
                user_map[user_id] = (
                    u["user"]["profile"].get("display_name") or
                    u["user"]["profile"].get("real_name", user_id)
                )
            except:
                user_map[user_id] = user_id

        try:
            info = await web_client.conversations_info(channel=channel_id)
            desc = (
                info["channel"].get("purpose", {}).get("value", "") or
                info["channel"].get("topic", {}).get("value", "")
            )
        except:
            desc = ""

        msg = {
            "channel": f"#{channel_name}",
            "sender": user_map.get(user_id, user_id),
            "text": text,
            "ts": event.get("ts", ""),
            "channel_desc": desc
        }
        messages.append(msg)
        messages[:] = messages[-100:]
        print(f"📨 [{channel_name}] {msg['sender']}: {text[:60]}")

    socket_client.socket_mode_request_listeners.append(handle)
    try:
        await socket_client.connect()
        print("✅ Slack Socket Mode connected")
    except Exception as e:
        print(f"❌ Socket Mode connection failed: {e}")
        raise
    
    # Keep alive without blocking
    while True:
        await asyncio.sleep(30)
        print(f"💓 Alive — {len(messages)} messages buffered")

async def main():
    await asyncio.gather(
        start_web_server(),
        start_slack()
    )

if __name__ == "__main__":
    asyncio.run(main())
