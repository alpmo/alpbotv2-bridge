import os
import asyncio
from slack_sdk.socket_mode.aiohttp import SocketModeClient
from slack_sdk.web.async_client import AsyncWebClient
from aiohttp import web

SLACK_BOT_TOKEN = os.environ["SLACK_BOT_TOKEN"]
SLACK_APP_TOKEN = os.environ["SLACK_APP_TOKEN"]

messages = []

def is_merchant_channel(name):
    skip = {"alpine-bot","alpine-growth-initiative","general","leads-alpine","alpine-sales-monarchs"}
    return name.startswith("alpine-") and name not in skip

async def slack_listener():
    web_client = AsyncWebClient(token=SLACK_BOT_TOKEN)
    channel_map = {}
    user_map = {}
    resp = await web_client.conversations_list(types="public_channel,private_channel", limit=200)
    for ch in resp["channels"]:
        channel_map[ch["id"]] = ch["name"]
    print(f"Watching {sum(1 for n in channel_map.values() if is_merchant_channel(n))} merchant channels")
    socket_client = SocketModeClient(app_token=SLACK_APP_TOKEN, web_client=web_client)

    async def handle(client, req):
        from slack_sdk.socket_mode.response import SocketModeResponse
        await client.send_socket_mode_response(SocketModeResponse(envelope_id=req.envelope_id))
        event = req.payload.get("event", {})
        if event.get("type") != "message" or event.get("subtype") or event.get("bot_id"):
            return
        channel_name = channel_map.get(event.get("channel",""), "")
        if not is_merchant_channel(channel_name):
            return
        user_id = event.get("user","")
        if user_id not in user_map:
            try:
                u = await web_client.users_info(user=user_id)
                user_map[user_id] = u["user"]["profile"].get("display_name") or u["user"]["profile"].get("real_name", user_id)
            except:
                user_map[user_id] = user_id
        try:
            info = await web_client.conversations_info(channel=event.get("channel"))
            desc = info["channel"].get("purpose",{}).get("value","") or info["channel"].get("topic",{}).get("value","")
        except:
            desc = ""
        msg = {
            "channel": f"#{channel_name}",
            "sender": user_map.get(user_id, user_id),
            "text": event.get("text",""),
            "ts": event.get("ts",""),
            "channel_desc": desc
        }
        messages.append(msg)
        messages[:] = messages[-100:]
        print(f"[{channel_name}] {msg['sender']}: {msg['text'][:60]}")

    socket_client.socket_mode_request_listeners.append(handle)
    await socket_client.connect()
    await asyncio.sleep(float("inf"))

async def get_messages(request):
    since = float(request.rel_url.query.get("since", 0))
    result = [m for m in messages if float(m.get("ts", 0)) > since]
    return web.json_response({"messages": result}, headers={"Access-Control-Allow-Origin": "*"})

async def health(request):
    return web.json_response({"ok": True, "buffered": len(messages)})

async def main():
    app = web.Application()
    app.router.add_get("/messages", get_messages)
    app.router.add_get("/health", health)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", int(os.environ.get("PORT", 8080)))
    await site.start()
    print(f"✅ Bridge running on port {os.environ.get('PORT', 8080)}")
    await slack_listener()

asyncio.run(main())
