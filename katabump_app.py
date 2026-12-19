#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# KataBump 保活：定时登录 dashboard.katabump.com（要求 4 天内登录一次）
import os, re, sys, time, random, subprocess, requests
from seleniumbase import SB

EMAIL = os.environ.get("EMAIL") or ""
PASSWORD = os.environ.get("PASSWORD") or ""
TG_CHAT_ID = os.environ.get("TG_CHAT_ID") or ""
TG_BOT_TOKEN = os.environ.get("TG_BOT_TOKEN") or ""

BASE_URL = "https://dashboard.katabump.com"
SERVER_ID = os.environ.get("SERVER_ID") or "412287"

if not (EMAIL and PASSWORD):
    print("未配置 EMAIL 和 PASSWORD，脚本终止。")
    sys.exit(1)


def send_telegram(message):
    if not TG_BOT_TOKEN or not TG_CHAT_ID:
        print("Telegram 未配置，跳过通知")
        return
    try:
        requests.post(
            f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage",
            json={"chat_id": TG_CHAT_ID, "text": message},
            timeout=10,
        )
        print("Telegram 通知已发送")
    except Exception as e:
        print(f"Telegram 发送失败: {e}")


def notify(status, error=""):
    now = time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(time.time() + 8 * 3600))
    lines = ["KataBump 登录保活", "", status, f"登录时间: {now}"]
    if error:
        lines.append(f"错误信息: {error}")
    send_telegram("\n".join(lines))


def turnstile_present(sb):
    try:
        return bool(sb.execute_script(
            "return document.querySelector('input[name=\"cf-turnstile-response\"],"
            " iframe[src*=\"challenges.cloudflare.com\"], .cf-turnstile') !== null;"
        ))
    except Exception:
        return False


def turnstile_token(sb):
    try:
        return sb.execute_script(
            "var el=document.querySelector('input[name=\"cf-turnstile-response\"]');"
            "return el ? (el.value || '') : '';"
        ) or ""
    except Exception:
        return ""


TS_COORDS_JS = """
function findWidget(root) {
    var els = root.querySelectorAll(
        'iframe[src*="challenges.cloudflare.com"], .cf-turnstile, [id*="cf-chl"]');
    for (var i = 0; i < els.length; i++) {
        var r = els[i].getBoundingClientRect();
        if (r.width > 50 && r.height > 20) return els[i];
    }
    var all = root.querySelectorAll('*');
    for (var j = 0; j < all.length; j++) {
        if (all[j].shadowRoot) {
            var f = findWidget(all[j].shadowRoot);
            if (f) return f;
        }
    }
    return null;
}
function boxFromTokenInput() {
    var el = document.querySelector('input[name="cf-turnstile-response"]');
    var cur = el ? el.parentElement : null;
    for (var k = 0; k < 6 && cur; k++) {
        var r = cur.getBoundingClientRect();
        if (r.width > 100 && r.width < 600 && r.height > 30 && r.height < 140) return cur;
        cur = cur.parentElement;
    }
    return null;
}
var hit = findWidget(document) || boxFromTokenInput();
if (!hit) return null;
var hr = hit.getBoundingClientRect();
return {cx: Math.round(hr.x + 30), cy: Math.round(hr.y + hr.height / 2)};
"""


def _xdotool_click(sb, coords):
    wi = sb.execute_script(
        "return '' + (window.screenX || 0) + '|' + (window.screenY || 0) + '|' +"
        " window.outerHeight + '|' + window.innerHeight;"
    )
    parts = str(wi).split("|")
    sx, sy = int(parts[0] or 0), int(parts[1] or 0)
    bar = int(parts[2] or 800) - int(parts[3] or 768)
    ax = int(coords["cx"]) + sx
    ay = int(coords["cy"]) + sy + bar
    print(f"底层点击 Turnstile ({ax}, {ay})")
    for cls in ["chrome", "chromium", "Chromium", "Chrome", "google-chrome"]:
        try:
            r = subprocess.run(
                ["xdotool", "search", "--onlyvisible", "--class", cls],
                capture_output=True, text=True, timeout=3,
            )
            wids = [w for w in r.stdout.strip().split("\n") if w.strip()]
            if wids:
                subprocess.run(["xdotool", "windowactivate", "--sync", wids[0]],
                               timeout=3, stderr=subprocess.DEVNULL)
                time.sleep(0.2)
                break
        except Exception:
            pass
    subprocess.run(["xdotool", "mousemove", str(ax), str(ay)],
                   timeout=5, stderr=subprocess.DEVNULL)
    time.sleep(0.15)
    subprocess.run(["xdotool", "click", "1"], timeout=2, stderr=subprocess.DEVNULL)


def click_turnstile(sb):
    # 先 xdotool 底层点击（原 bot-hosting 脚本验证过的方法）
    try:
        coords = sb.execute_script(TS_COORDS_JS)
        if coords:
            _xdotool_click(sb, coords)
            return True
    except Exception as e:
        print(f"底层点击失败: {e}")
    # 兜底 cdp 点击
    try:
        sb.cdp.click_captcha() if getattr(sb,"cdp",None) else sb.click("input[type=checkbox]")
        return True
    except Exception as e:
        print(f"click_captcha 出错: {e}")
        return False


def handle_turnstile(sb, timeout=90):
    if turnstile_token(sb):
        print("Turnstile 已通过")
        return True
    deadline = time.time() + timeout
    next_click = time.time() + 8
    clicks = 0
    while time.time() < deadline:
        if turnstile_token(sb):
            print("Turnstile 已通过")
            return True
        if time.time() >= next_click:
            clicks += 1
            print(f"第 {clicks} 次点击 Turnstile 验证框...")
            click_turnstile(sb)
            next_click = time.time() + 10 + random.uniform(0, 3)
        time.sleep(2)
    return bool(turnstile_token(sb))


def extract_expiry(sb):
    try:
        text = sb.execute_script("return document.body ? document.body.innerText : '';") or ""
    except Exception:
        return ""
    m = re.search(r"到期时间\s*(\d{4}-\d{2}-\d{2})", text)
    if m:
        return m.group(1)
    m = re.search(r"(\d{4}-\d{2}-\d{2})", text)
    return m.group(1) if m else ""


def click_button_by_text(sb, texts):
    """按按钮文字精确匹配点击（避免误点“删除服务器”）。"""
    script = """
    var texts = arguments[0];
    var btns = document.querySelectorAll('button, a, input[type="submit"]');
    for (var i = 0; i < btns.length; i++) {
        var t = (btns[i].innerText || btns[i].value || '').trim();
        if (texts.indexOf(t) !== -1) { btns[i].click(); return t; }
    }
    return '';
    """
    try:
        return sb.execute_script(script, texts) or ""
    except Exception as e:
        print(f"按文字点击失败: {e}")
        return ""


def main():
    is_proxy = os.environ.get("IS_PROXY", "false").lower() == "true"
    proxy_server = os.environ.get("PROXY_SERVER", "").strip() or "http://127.0.0.1:1080"
    headless = os.environ.get("HEADLESS", "false").lower() == "true"

    sb_kwargs = {"uc": True, "headless": headless, "locale_code": "en-US"}
    if is_proxy:
        print(f"挂载代理: {proxy_server}")
        sb_kwargs["proxy"] = proxy_server
    else:
        print("未使用代理，直连访问")

    with SB(**sb_kwargs) as sb:
        try:
            print(f"访问 {BASE_URL}/auth/login")
            try:
                sb.uc_open_with_reconnect(f"{BASE_URL}/auth/login", reconnect_time=6)
            except Exception:
                sb.open(f"{BASE_URL}/auth/login")
            sb.sleep(5)
            print(f"当前URL: {sb.get_current_url()}, Title: {sb.get_title()}")

            # 先过可能的全页 Cloudflare 挑战，再找表单
            if turnstile_present(sb) and not sb.is_element_present('input[type="password"]'):
                print("疑似全页挑战，先处理 Turnstile...")
                handle_turnstile(sb)
                sb.sleep(3)

            # 经代理打开可能慢：最多等 30 秒轮询邮箱框，别一上来就判死
            email_candidates = [
                'input[type="email"]', 'input[name="email"]',
                'input[name*="email" i]', 'input[id*="email" i]',
                'input[autocomplete="email"]', 'input[autocomplete="username"]',
                'input[placeholder*="mail" i]', 'input[type="text"]',
            ]
            email_sel = None
            for i in range(30):
                for sel in email_candidates:
                    if sb.is_element_present(sel):
                        email_sel = sel
                        break
                if email_sel:
                    break
                if i in (5, 12, 20):
                    print("表单未出现，尝试点击挑战验证框...")
                    click_turnstile(sb)
                sb.sleep(3)
            if not email_sel:
                print("没找到邮箱输入框，页面上的 input 属性（不含值）：")
                try:
                    print(sb.execute_script(
                        "return Array.from(document.querySelectorAll('input'))"
                        ".map(function(e){return [e.type,e.name,e.id,e.placeholder,"
                        "e.autocomplete].join('|')}).join('\\n') || '(无 input)';"
                    ))
                except Exception as e:
                    print(f"读 input 失败: {e}")
                print("页面内容前 800 字：")
                try:
                    print(str(sb.execute_script(
                        "return document.body ? document.body.innerText : '';"))[:800])
                except Exception as e:
                    print(f"读页面失败: {e}")
                notify("登录失败", "没找到邮箱输入框")
                return

            print(f"填写邮箱... ({email_sel})")
            sb.input(email_sel, EMAIL)
            sb.sleep(1)
            print("填写密码...")
            sb.input('input[type="password"]', PASSWORD)
            sb.sleep(2)

            if turnstile_present(sb):
                if not handle_turnstile(sb):
                    print("Turnstile 验证未通过")
                    notify("登录失败", "Turnstile 验证未通过")
                    return
            else:
                print("未检测到 Turnstile")

            if sb.is_element_present('button[type="submit"], input[type="submit"]'):
                sb.click('button[type="submit"], input[type="submit"]')
            else:
                clicked = click_button_by_text(
                    sb, ["Login", "Log in", "Sign in", "登录"])
                if not clicked:
                    print("没找到登录按钮，页面内容前 800 字：")
                    try:
                        print(str(sb.execute_script("return document.body ? document.body.innerText : '';"))[:800])
                    except Exception:
                        pass
                    notify("登录失败", "没找到登录按钮")
                    return
            print("已提交登录")
            sb.sleep(6)
            sb.wait_for_ready_state_complete()

            current_url = sb.get_current_url()
            print(f"当前URL: {current_url}, Title: {sb.get_title()}")

            if "/auth/login" in current_url:
                print("仍在登录页，登录失败")
                notify("登录失败", "提交后仍在登录页")
                return

            print("登录成功，进入服务器页面...")
            sb.open(f"{BASE_URL}/servers/edit?id={SERVER_ID}")
            sb.wait_for_ready_state_complete()
            sb.sleep(3)
            print(f"当前URL: {sb.get_current_url()}")

            expiry_before = extract_expiry(sb)
            if expiry_before:
                print(f"续期前到期时间: {expiry_before}")

            # 每天检查一次，只在到期前 1 天内才点续期（实际效果约每 4 天续一次，
            # 且自动对齐真实到期日，不受月份天数影响）。手动运行可 FORCE_RENEW=true 强制点。
            force = os.environ.get("FORCE_RENEW", "false").lower() == "true"
            if expiry_before and not force:
                try:
                    exp = time.mktime(time.strptime(expiry_before, "%Y-%m-%d"))
                    days_left = (exp - time.time()) / 86400
                    print(f"距到期还有 {days_left:.1f} 天")
                    if days_left > 1:
                        print("未到续期窗口，本次不点续期")
                        return
                except Exception as e:
                    print(f"到期时间解析失败，继续尝试续期: {e}")

            clicked = click_button_by_text(sb, ["续期", "Renew"])
            if not clicked:
                print("没找到续期按钮")
                notify("续期失败", "服务器页面没找到续期按钮")
                return
            print(f"已点击「{clicked}」按钮")
            sb.sleep(5)
            print("点击后页面文字前 1000 字：")
            try:
                print(str(sb.execute_script(
                    "return document.body ? document.body.innerText : '';"))[:1000])
                print("页面按钮：", sb.execute_script(
                    "return Array.from(document.querySelectorAll('button,a'))"
                    ".map(function(e){return (e.innerText||'').trim()})"
                    ".filter(function(t){return t}).join(' | ');"))
            except Exception as e:
                print(f"读页面失败: {e}")

            # 点续期后可能弹确认框 / Turnstile
            if turnstile_present(sb) and not turnstile_token(sb):
                if not handle_turnstile(sb):
                    print("续期弹窗 Turnstile 未通过")
                    notify("续期失败", "续期弹窗 Turnstile 未通过")
                    return
            # 只有弹了确认框才点确认，避免把页面上的续期按钮点第二遍
            try:
                modal_open = bool(sb.execute_script(
                    "var m=document.querySelector('[role=\"dialog\"], .modal.show, .modal.in');"
                    "return !!(m && m.offsetParent !== null);"
                ))
            except Exception:
                modal_open = False
            if modal_open:
                confirm = click_button_by_text(
                    sb, ["确认续期", "确认", "确定", "续期", "Renew", "Confirm"]
                )
                if confirm:
                    print(f"已点击确认按钮「{confirm}」")
            sb.sleep(5)

            sb.refresh()
            sb.wait_for_ready_state_complete()
            sb.sleep(3)
            expiry_after = extract_expiry(sb)
            print(f"续期后到期时间: {expiry_after or '未提取到'}")

            if expiry_after and expiry_before and expiry_after > expiry_before:
                notify(f"续期成功，到期时间 {expiry_before} -> {expiry_after}")
            elif expiry_after and not expiry_before:
                notify(f"已点击续期，到期时间 {expiry_after}，请确认")
            else:
                notify("已点击续期但到期时间未变化，请手动检查",
                       f"续期前 {expiry_before or '?'}，续期后 {expiry_after or '?'}")
        except Exception as e:
            print(f"登录过程异常: {type(e).__name__}: {str(e)[:200]}")
            notify("登录失败", f"{type(e).__name__}: {str(e)[:150]}")


if __name__ == "__main__":
    main()
