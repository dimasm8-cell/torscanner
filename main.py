#!/usr/bin/env python3
"""Android Tor Scanner — белый текст в полях, адаптивный UI + буфер обмена."""
import threading
import queue
import socket
import ssl
import statistics
import time
import json
import urllib.request
import urllib.error
from concurrent.futures import ThreadPoolExecutor

from kivy.app import App
from kivy.lang import Builder
from kivy.factory import Factory
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.core.clipboard import Clipboard
from kivy.uix.button import Button
from kivy.uix.textinput import TextInput
from kivy.properties import ListProperty
from kivy.utils import platform

DEFAULT_INPUT = (
    "https://raw.githubusercontent.com/igareck/vpn-configs-for-russia/main/"
    "TOR-BRIDGES/TOR_BRIDGES_OBFS4.txt"
)


def android_toast(msg):
    if platform == "android":
        try:
            from jnius import autoclass
            activity = autoclass("org.kivy.android.PythonActivity").mActivity
            Toast = autoclass("android.widget.Toast")
            String = autoclass("java.lang.String")
            Toast.makeText(activity, String(msg), Toast.LENGTH_SHORT).show()
        except Exception:
            pass


class RoundedButton(Button):
    bg_color = ListProperty([0.22, 0.25, 0.34, 1])
    bg_color_down = ListProperty([0.16, 0.18, 0.26, 1])


class ModernInput(TextInput):
    pass


Factory.register("RoundedButton", cls=RoundedButton)
Factory.register("ModernInput", cls=ModernInput)


# ---------- Логика сканера ----------

def normalize_url(url):
    if url.startswith("https://github.com/") and "/blob/" in url:
        return url.replace(
            "https://github.com/", "https://raw.githubusercontent.com/", 1
        ).replace("/blob/", "/", 1)
    return url


def parse_text(text):
    relays = []
    for line in text.splitlines():
        parts = line.strip().split()
        if parts and parts[0].lower() == "bridge":
            parts = parts[1:]
        if len(parts) < 2 or parts[0].startswith("#"):
            continue
        transport = ""
        if ":" not in parts[0]:
            transport, parts = parts[0], parts[1:]
        if not parts:
            continue
        addr = parts[0]
        fp = parts[1] if len(parts) > 1 and "=" not in parts[1] else ""
        extra = " ".join(parts[2 if fp else 1:])
        relays.append({
            "fingerprint": fp,
            "or_addresses": [addr],
            "country": "",
            "transport": transport,
            "extra": extra,
        })
    return relays


def fetch_url(url, timeout=12):
    req = urllib.request.Request(
        url, headers={"User-Agent": "Mozilla/5.0 TorScanner/1.0"}
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()
    except Exception as first_exc:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
                return resp.read()
        except Exception:
            raise first_exc


def get_relays(source):
    src = source.strip()
    if not src:
        raise ValueError("Пустая ссылка или текст")

    first = src.splitlines()[0].strip().lower()
    if (
        "\n" in src
        or first.startswith("bridge ")
        or first.startswith("obfs4 ")
        or first.startswith("webtunnel ")
        or first.startswith("snowflake ")
    ):
        relays = parse_text(src)
        if not relays:
            raise ValueError("В тексте не найдено строк с мостами")
        return relays

    src = normalize_url(src)
    if src.startswith("http://") or src.startswith("https://"):
        data = fetch_url(src)
    else:
        with open(src, "rb") as f:
            data = f.read()

    text = data.decode("utf-8", "replace")
    if text.lstrip().startswith("{"):
        relays = json.loads(text).get("relays", [])
    else:
        relays = parse_text(text)

    if not relays:
        raise ValueError("Список пуст или не распознан")
    return relays


def split_addr(addr):
    host, _, port = addr.rpartition(":")
    if not host or not port:
        raise ValueError("bad addr")
    return host.strip("[]"), int(port)


def probe(host, port, timeout, use_tls):
    t0 = time.perf_counter()
    try:
        sock = socket.create_connection((host, port), timeout=timeout)
    except OSError:
        return None
    tcp_ms = (time.perf_counter() - t0) * 1000
    tls_ms = None
    try:
        if use_tls:
            try:
                ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
                ctx.check_hostname = False
                ctx.verify_mode = ssl.CERT_NONE
                t1 = time.perf_counter()
                sock.settimeout(timeout)
                with ctx.wrap_socket(sock, server_hostname=None) as ssock:
                    ssock.settimeout(timeout)
                    tls_ms = (time.perf_counter() - t1) * 1000
            except (OSError, ssl.SSLError):
                pass
    finally:
        try:
            sock.close()
        except OSError:
            pass
    return tcp_ms, tls_ms


def check(relay, stop, alive, timeout, attempts, use_tls, progress, plock):
    try:
        if stop.is_set():
            return
        addrs = relay.get("or_addresses") or []
        if not addrs:
            return
        try:
            host, port = split_addr(addrs[0])
        except ValueError:
            return

        tcp, tls = [], []
        for _ in range(attempts):
            if stop.is_set():
                return
            r = probe(host, port, timeout, use_tls)
            if r:
                tcp.append(r[0])
                if r[1] is not None:
                    tls.append(r[1])
        if not tcp:
            return

        alive.put({
            "address": addrs[0],
            "fingerprint": relay.get("fingerprint", ""),
            "country": relay.get("country", ""),
            "availability": round(100 * len(tcp) / attempts),
            "tcp_ms": round(statistics.mean(tcp), 1),
            "tcp_min_ms": round(min(tcp), 1),
            "tls_ms": round(statistics.mean(tls), 1) if tls else None,
            "tls_ok": bool(tls),
            "transport": relay.get("transport", ""),
            "extra": relay.get("extra", ""),
        })
    finally:
        with plock:
            progress["done"] += 1


# ---------- KV интерфейс ----------

KV = r"""
#:import dp kivy.metrics.dp

<RoundedButton>:
    background_normal: ''
    background_active: ''
    background_color: 0, 0, 0, 0
    color: 1, 1, 1, 1
    font_size: dp(12)
    bold: True
    halign: 'center'
    valign: 'middle'
    text_size: self.width - dp(8), self.height - dp(4)
    canvas.before:
        Color:
            rgba: self.bg_color if self.state == 'normal' else self.bg_color_down
        RoundedRectangle:
            pos: self.pos
            size: self.size
            radius: [dp(8)]
        Color:
            rgba: 1, 1, 1, 1

<ModernInput>:
    background_normal: ''
    background_active: ''
    background_color: 0, 0, 0, 0
    foreground_color: 1, 1, 1, 1
    hint_text_color: 0.58, 0.62, 0.72, 1
    cursor_color: 0.35, 0.70, 1, 1
    font_size: dp(12)
    canvas.before:
        Color:
            rgba: 0.10, 0.11, 0.15, 1
        RoundedRectangle:
            pos: self.pos
            size: self.size
            radius: [dp(8)]
        Color:
            rgba: (0.32, 0.58, 0.95, 1) if self.focus else (0.20, 0.22, 0.30, 1)
        Line:
            rounded_rectangle: (self.x, self.y, self.width, self.height, dp(8))
            width: dp(1)
        Color:
            rgba: self.foreground_color

BoxLayout:
    orientation: 'vertical'
    padding: dp(12), dp(10), dp(12), dp(10)
    spacing: dp(8)
    canvas.before:
        Color:
            rgba: 0.07, 0.075, 0.095, 1
        Rectangle:
            pos: self.pos
            size: self.size

    # Заголовок
    BoxLayout:
        orientation: 'vertical'
        size_hint_y: None
        height: dp(46)
        spacing: dp(2)
        Label:
            text: 'Tor Bridge Scanner'
            color: 1, 1, 1, 1
            font_size: dp(20)
            bold: True
            halign: 'left'
            valign: 'middle'
            text_size: self.size
            size_hint_y: None
            height: dp(28)
        Label:
            text: 'Поиск рабочих мостов и копирование в буфер'
            color: 0.72, 0.76, 0.86, 1
            font_size: dp(11)
            halign: 'left'
            valign: 'middle'
            text_size: self.size
            size_hint_y: None
            height: dp(16)

    # Ссылка / текст
    BoxLayout:
        orientation: 'vertical'
        size_hint_y: None
        height: dp(66)
        spacing: dp(4)
        Label:
            text: 'Ссылка на список или вставьте текст мостов:'
            color: 0.78, 0.82, 0.90, 1
            font_size: dp(11)
            halign: 'left'
            valign: 'middle'
            text_size: self.size
            size_hint_y: None
            height: dp(18)
        ModernInput:
            id: input_field
            text: app.DEFAULT_INPUT
            multiline: False
            size_hint_y: None
            height: dp(44)
            padding: [dp(10), dp(12), dp(10), dp(8)]

    # Управление
    BoxLayout:
        orientation: 'horizontal'
        size_hint_y: None
        height: dp(44)
        spacing: dp(8)
        Label:
            text: 'Найти:'
            color: 0.85, 0.88, 0.94, 1
            font_size: dp(12)
            size_hint_x: None
            width: dp(58)
            halign: 'left'
            valign: 'middle'
            text_size: self.size
        ModernInput:
            id: count_field
            text: '5'
            multiline: False
            input_type: 'number'
            input_filter: 'int'
            size_hint_x: None
            width: dp(56)
            font_size: dp(14)
            padding: [dp(14), dp(11), dp(8), dp(8)]
        RoundedButton:
            id: scan_btn
            text: 'Scan'
            bg_color: 0.18, 0.52, 0.96, 1
            bg_color_down: 0.14, 0.40, 0.75, 1
            on_release: app.on_scan_button()

    # Статус
    BoxLayout:
        orientation: 'vertical'
        size_hint_y: None
        height: dp(48)
        padding: [dp(10), dp(6), dp(10), dp(6)]
        canvas.before:
            Color:
                rgba: 0.11, 0.12, 0.16, 1
            RoundedRectangle:
                pos: self.pos
                size: self.size
                radius: [dp(8)]
        Label:
            id: status_label
            text: 'Готов к сканированию'
            color: 0.85, 0.88, 0.95, 1
            font_size: dp(11)
            halign: 'left'
            valign: 'middle'
            text_size: self.size

    # Результат
    ModernInput:
        id: output_field
        readonly: True
        multiline: True
        hint_text: 'Здесь появятся найденные мосты и их метрики...'
        font_size: dp(11)
        padding: [dp(10), dp(10), dp(10), dp(10)]

    # Кнопки копирования
    BoxLayout:
        orientation: 'horizontal'
        size_hint_y: None
        height: dp(46)
        spacing: dp(8)
        RoundedButton:
            text: 'Копировать мосты'
            bg_color: 0.16, 0.68, 0.40, 1
            bg_color_down: 0.12, 0.52, 0.30, 1
            on_release: app.copy_bridges()
        RoundedButton:
            text: 'Копировать torrc'
            bg_color: 0.22, 0.25, 0.34, 1
            bg_color_down: 0.16, 0.18, 0.25, 1
            on_release: app.copy_cfg()
"""


class ScannerApp(App):
    DEFAULT_INPUT = DEFAULT_INPUT

    COLOR_OK = (0.30, 0.90, 0.50, 1)
    COLOR_ERR = (1.00, 0.40, 0.40, 1)
    COLOR_WARN = (1.00, 0.82, 0.30, 1)
    COLOR_INFO = (0.88, 0.91, 0.97, 1)

    def build(self):
        Window.clearcolor = (0.07, 0.075, 0.095, 1)
        Window.softinput_mode = "pan"
        self.scanning = False
        self.stop_event = threading.Event()
        self.found = []
        self.ui = Builder.load_string(KV)
        return self.ui

    def set_status(self, text, color=None):
        def _upd(_dt):
            lbl = self.ui.ids.status_label
            lbl.text = text
            if color is not None:
                lbl.color = color
        Clock.schedule_once(_upd, 0)

    def set_output(self, text):
        def _upd(_dt):
            self.ui.ids.output_field.text = text
        Clock.schedule_once(_upd, 0)

    def on_scan_button(self):
        if self.scanning:
            self.stop_event.set()
            self.set_status("Остановка…", self.COLOR_WARN)
            return

        url = self.ui.ids.input_field.text.strip()
        if not url:
            self.set_status("Введите ссылку или вставьте текст", self.COLOR_ERR)
            return

        try:
            count = int(self.ui.ids.count_field.text.strip())
        except ValueError:
            count = 5
        count = max(1, min(count, 50))
        self.ui.ids.count_field.text = str(count)

        self.found = []
        self.ui.ids.output_field.text = ""
        self.scanning = True
        self.stop_event = threading.Event()

        btn = self.ui.ids.scan_btn
        btn.text = "Стоп"
        btn.bg_color = [0.85, 0.25, 0.25, 1]
        btn.bg_color_down = [0.65, 0.18, 0.18, 1]

        self.set_status("Загрузка списка мостов…", self.COLOR_INFO)
        threading.Thread(
            target=self._scan_thread, args=(url, count), daemon=True
        ).start()

    def _reset_scan_button(self):
        def _upd(_dt):
            btn = self.ui.ids.scan_btn
            btn.text = "Scan"
            btn.bg_color = [0.18, 0.52, 0.96, 1]
            btn.bg_color_down = [0.14, 0.40, 0.75, 1]
            self.scanning = False
        Clock.schedule_once(_upd, 0)

    def _scan_thread(self, url, count):
        pool = None
        try:
            relays = get_relays(url)
            if self.stop_event.is_set():
                return

            total = len(relays)
            self.set_status(
                f"Получено {total} реле. Проверяю доступность…", self.COLOR_INFO
            )

            stop = self.stop_event
            alive = queue.Queue()
            progress = {"done": 0}
            plock = threading.Lock()

            timeout = 1.5
            attempts = 2
            min_avail = 50
            max_rtt = 2000.0

            pool = ThreadPoolExecutor(max_workers=30)
            for r in relays:
                use_tls = not bool(r.get("transport"))
                pool.submit(
                    check, r, stop, alive, timeout, attempts,
                    use_tls, progress, plock
                )

            found = []
            last_ui = 0.0

            while not stop.is_set():
                try:
                    res = alive.get(timeout=0.3)
                except queue.Empty:
                    with plock:
                        done = progress["done"]
                    if done >= total and alive.empty():
                        break
                    now = time.time()
                    if now - last_ui > 1.0:
                        last_ui = now
                        self.set_status(
                            f"Проверено {done}/{total}. Найдено: {len(found)}/{count}",
                            self.COLOR_INFO,
                        )
                    continue

                if res["availability"] >= min_avail and res["tcp_ms"] <= max_rtt:
                    found.append(res)
                    self._render_results(found)
                    self.set_status(
                        f"Найдено {len(found)} из {count}",
                        self.COLOR_INFO,
                    )
                    if len(found) >= count:
                        break

            found.sort(key=lambda r: (
                not (r["tls_ok"] or r["transport"]),
                -r["availability"],
                r["tcp_ms"],
            ))
            self.found = found

            if found:
                self._render_results(found)
                self.set_status(
                    f"Готово: найдено {len(found)} рабочих мостов", self.COLOR_OK
                )
                android_toast(f"Найдено мостов: {len(found)}")
            else:
                self.set_output("")
                if stop.is_set():
                    self.set_status("Остановлено. Мосты не найдены", self.COLOR_WARN)
                else:
                    self.set_status(
                        "Мосты не найдены. Проверьте сеть или список",
                        self.COLOR_ERR,
                    )
        except Exception as e:
            msg = str(e) or e.__class__.__name__
            short = msg if len(msg) <= 80 else msg[:77] + "..."
            self.set_status(f"Ошибка: {short}", self.COLOR_ERR)
            self.set_output(
                "Не удалось выполнить сканирование.\n\n"
                f"Причина: {msg}\n\n"
                "Что можно сделать:\n"
                "1. Проверьте подключение к интернету.\n"
                "2. Если GitHub заблокирован — откройте ссылку в браузере, "
                "скопируйте текст списка мостов и вставьте его в поле выше "
                "вместо URL.\n"
                "3. Или включите VPN на время загрузки списка."
            )
        finally:
            self.stop_event.set()
            if pool is not None:
                try:
                    pool.shutdown(wait=False, cancel_futures=True)
                except TypeError:
                    pool.shutdown(wait=False)
            self._reset_scan_button()

    def _format_lines(self, found):
        info_lines = []
        bridge_lines = []
        for r in found:
            tls = ""
            if not r["transport"]:
                tls = f" | tls {str(r['tls_ms']) + ' ms' if r['tls_ok'] else 'fail'}"
            info = (
                f"# {r['country'].upper() or r['transport'].upper() or 'TOR'} "
                f"| avail {r['availability']}% "
                f"| tcp avg {r['tcp_ms']} ms (min {r['tcp_min_ms']}){tls}"
            )
            bridge = " ".join(x for x in [
                "Bridge", r["transport"], r["address"], r["fingerprint"], r["extra"]
            ] if x)
            info_lines.append(info)
            bridge_lines.append(bridge)
        return info_lines, bridge_lines

    def _render_results(self, found):
        info_lines, bridge_lines = self._format_lines(found)
        out = []
        for info, bridge in zip(info_lines, bridge_lines):
            out.append(info)
            out.append(bridge)

        transports = sorted({r["transport"] for r in found if r["transport"]})
        for t in transports:
            if t == "obfs4":
                out.append("ClientTransportPlugin obfs4 exec /usr/bin/obfs4proxy")
        out.append("UseBridges 1")
        out.append("")
        out.append("# «Копировать мосты» — строки для Orbot / Tor Browser")
        out.append("# «Копировать torrc» — полный конфиг для torrc")

        self.set_output("\n".join(out))

    def copy_bridges(self):
        if not self.found:
            self.set_status("Сначала выполните сканирование", self.COLOR_WARN)
            return
        lines = []
        for r in self.found:
            line = " ".join(x for x in [
                r["transport"], r["address"], r["fingerprint"], r["extra"]
            ] if x)
            if line:
                if not r["transport"]:
                    line = "Bridge " + line
                lines.append(line)
        text = "\n".join(lines)
        try:
            Clipboard.copy(text)
            self.set_status(
                f"Скопировано мостов: {len(lines)}", self.COLOR_OK
            )
            android_toast(f"Скопировано мостов: {len(lines)}")
        except Exception as e:
            self.set_status(f"Ошибка буфера: {e}", self.COLOR_ERR)

    def copy_cfg(self):
        if not self.found:
            self.set_status("Сначала выполните сканирование", self.COLOR_WARN)
            return
        info_lines, bridge_lines = self._format_lines(self.found)
        out = []
        for info, bridge in zip(info_lines, bridge_lines):
            out.append(info)
            out.append(bridge)

        transports = sorted({r["transport"] for r in self.found if r["transport"]})
        for t in transports:
            if t == "obfs4":
                out.append("ClientTransportPlugin obfs4 exec /usr/bin/obfs4proxy")
        out.append("UseBridges 1")
        text = "\n".join(out)
        try:
            Clipboard.copy(text)
            self.set_status("torrc-конфиг скопирован в буфер", self.COLOR_OK)
            android_toast("torrc скопирован")
        except Exception as e:
            self.set_status(f"Ошибка буфера: {e}", self.COLOR_ERR)


if __name__ == "__main__":
    ScannerApp().run()
