"""WeChat push notifier supporting Official WeChat Test Account (wechat_mp), ServerChan, PushPlus, and WeCom."""

import json
import urllib.parse
import urllib.request
from datetime import datetime
from typing import Any, Dict


def _send_wechat_mp(title: str, content_md: str, cfg: Dict[str, Any]) -> Dict[str, Any]:
    app_id = str(cfg.get("app_id") or "").strip()
    app_secret = str(cfg.get("app_secret") or "").strip()
    open_id = str(cfg.get("open_id") or "").strip()
    template_id = str(cfg.get("template_id") or "").strip()

    if not all((app_id, app_secret, open_id, template_id)):
        return {
            "sent": False,
            "provider": "wechat_mp",
            "reason": "wechat_mp 缺少 app_id / app_secret / open_id / template_id 配置",
        }

    token_qs = urllib.parse.urlencode(
        {"grant_type": "client_credential", "appid": app_id, "secret": app_secret}
    )
    token_url = f"https://api.weixin.qq.com/cgi-bin/token?{token_qs}"
    with urllib.request.urlopen(token_url, timeout=15) as resp:
        token_data = json.loads(resp.read().decode("utf-8"))

    access_token = token_data.get("access_token")
    if not access_token:
        return {"sent": False, "provider": "wechat_mp", "reason": f"获取 access_token 失败: {token_data}"}

    send_url = f"https://api.weixin.qq.com/cgi-bin/message/template/send?access_token={urllib.parse.quote(access_token)}"
    compact_body = " | ".join(line.strip("- ").strip() for line in content_md.splitlines() if line.strip())
    payload = {
        "touser": open_id,
        "template_id": template_id,
        "data": {
            "title": {"value": title[:40]},
            "time": {"value": datetime.now().strftime("%Y-%m-%d %H:%M")},
            "content": {"value": compact_body[:180]},
        },
    }
    req = urllib.request.Request(
        send_url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        res = json.loads(resp.read().decode("utf-8"))
    return {"sent": res.get("errcode") == 0, "provider": "wechat_mp", "response": res}


def send_wechat_notice(title: str, content_md: str, notifier_cfg: Dict[str, Any]) -> Dict[str, Any]:
    cfg = notifier_cfg or {}
    provider = str(cfg.get("provider") or "none").lower()
    token = str(cfg.get("token") or "").strip()

    if provider == "none":
        return {"sent": False, "provider": provider, "reason": "notifier disabled"}

    if provider == "wechat_mp":
        return _send_wechat_mp(title, content_md, cfg)

    if not token:
        return {"sent": False, "provider": provider, "reason": "token empty"}

    if provider == "wecom":
        url = (
            token
            if token.startswith("https://") or token.startswith("http://")
            else f"https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key={urllib.parse.quote(token)}"
        )
        body = json.dumps(
            {
                "msgtype": "markdown",
                "markdown": {"content": f"### {title}\n{content_md}"},
            },
            ensure_ascii=False,
        ).encode("utf-8")
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=15) as resp:
            return {"sent": True, "provider": "wecom", "response": json.loads(resp.read().decode("utf-8"))}

    if provider == "serverchan":
        url = f"https://sctapi.ftqq.com/{token}.send"
        data = urllib.parse.urlencode({"title": title[:60], "desp": content_md}).encode("utf-8")
        req = urllib.request.Request(url, data=data, method="POST")
        with urllib.request.urlopen(req, timeout=15) as resp:
            return {"sent": True, "provider": "serverchan", "response": json.loads(resp.read().decode("utf-8"))}

    if provider == "pushplus":
        url = "https://www.pushplus.plus/send"
        body = json.dumps({"token": token, "title": title[:60], "content": content_md, "template": "markdown"}).encode(
            "utf-8"
        )
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=15) as resp:
            return {"sent": True, "provider": "pushplus", "response": json.loads(resp.read().decode("utf-8"))}

    if provider == "feishu":
        url = (
            token
            if token.startswith("https://") or token.startswith("http://")
            else f"https://open.feishu.cn/open-apis/bot/v2/hook/{urllib.parse.quote(token)}"
        )
        body = json.dumps(
            {"msg_type": "text", "content": {"text": f"{title}\n\n{content_md}"}},
            ensure_ascii=False,
        ).encode("utf-8")
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=15) as resp:
            return {"sent": True, "provider": "feishu", "response": json.loads(resp.read().decode("utf-8"))}

    return {"sent": False, "provider": provider, "reason": f"unsupported provider: {provider}"}
