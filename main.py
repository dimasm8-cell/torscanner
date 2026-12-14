#!/usr/bin/env python3
"""Android Tor Scanner — UI на Kivy + сканер мостов + буфер обмена."""
import threading
import queue
import socket
import ssl
import statistics
import time
import json
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from kivy.app import App
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.textinput import TextInput
from kivy.uix.label import Label
from kivy.clock import Clock
from kivy.core.clipboard import Clipboard

DEFAULT_INPUT = (
    "https://raw.githubusercontent.com/igareck/vpn-configs-for-russia/main/"
    "TOR-BRIDGES/TOR_BRIDGES_OBFS4.txt"
)

# ---------- Логика сканера (порт оригинального скрипта) ----------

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


def get_relays(source):
    source = normalize_url(source)
    if source.startswith("http://") or source.startswith("https://"):
        with urllib.request.urlopen(source, timeout=15) as resp:
            data = resp.read()
    else:
        with open(source, "rb") as f:
            data = f.read()
    text = data.decode("utf-8", "replace")
    if text.lstrip().startswith("{"):
        return json.loads(text).get("relays", [])
    return parse_text(text)


def split_addr(addr):
    host, _, port = addr.rpartition(":")
    return host.strip("[]"), int(port)


def probe(host, port, timeout, use_tls):
    t0 = time.perf_counter()
    try:
        sock = socket.create_connection((host, port), timeout=timeout)
    except OSError:
        return None
    tcp_ms = (time.perf_counter() - t0) * 1000
    tls_ms = None
    if use_tls:
        try:
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            t1 = time.perf_counter()
            sock.settimeout(timeout)
            with ctx.wrap_socket(sock, server_hostname=None):
                tls_ms = (time.perf_counter() - t1) * 1000
        except (OSError, ssl.SSLError):
            pass
    try:
        sock.close()
    except OSError:
        pass
    return tcp_ms, tls_ms


def check(relay, stop, alive, timeout, attempts, use_tls):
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


# ---------- UI ----------

class ScannerUI(BoxLayout):
    def __init__(self, **kw):
        super().__init__(orientation="vertical", padding=10, spacing=8, **kw)

        # URL / путь
        self.input_field = TextInput(
            text=DEFAULT_INPUT,
            size_hint_y=None, height=48,
            multiline=False, font_size=12,
            background_color=(1, 1, 1, 1),
            foreground_color=(0, 0, 0, 1),
        )
        self.add_widget(self.input_field)

        # Панель: count + Scan
        row = BoxLayout(size_hint_y=None, height=48, spacing=6)
        self.count_field = TextInput(
            text="5",
            size_hint_x=None, width=70,
            multiline=False, font_size=14,
            background_color=(1, 1, 1, 1),
            foreground_color=(0, 0, 0, 1),
        )
        row.add_widget(self.count_field)
        self.scan_btn = Button(text="Scan", font_size=14)
        self.scan_btn.bind(on_press=self.start_scan)
        row.add_widget(self.scan_btn)
        self.add_widget(row)

        # Статус
        self.status = Label(
            text="Готов",
            size_hint_y=None, height=28,
            font_size=12, color=(0, 0, 0, 1),
        )
        self.add_widget(self.status)

        # Результат
        self.output = TextInput(
            readonly=True, multiline=True, font_size=11,
            background_color=(1, 1, 1, 1),
            foreground_color=(0, 0, 0, 1),
        )
        self.add_widget(self.output)

        # Кнопки копирования
        row2 = BoxLayout(size_hint_y=None, height=50, spacing=6)
        self.copy_bridges_btn = Button(text="Копировать мосты", font_size=13)
        self.copy_bridges_btn.bind(on_press=lambda *_: self.copy_bridges())
        row2.add_widget(self.copy_bridges_btn)

        self.copy_cfg_btn = Button(text="Копировать конфиг", font_size=13)
        self.copy_cfg_btn.bind(on_press=lambda *_: self.copy_cfg())
        row2.add_widget(self.copy_cfg_btn)
        self.add_widget(row2)

        self.found = []

    # --- Управление скан-потоком ---

    def start_scan(self, *a):
        if self.scan_btn.disabled:
            return
        try:
            count = max(1, int(self.count_field.text.strip()))
        except ValueError:
            count = 5
        self.found = []
        self.output.text = ""
        self.scan_btn.disabled = True
        self.status.text = "Сканирую…"
        threading.Thread(
            target=self._scan_thread,
            args=(self.input_field.text.strip(), count),
            daemon=True,
        ).start()

    def _scan_thread(self, url, count):
        try:
            relays = get_relays(url)
            self._status(f"Получено {len(relays)} реле, проверяю…")

            stop = threading.Event()
            alive = queue.Queue()
            found = []
            timeout = 0.250

            pool = ThreadPoolExecutor(max_workers=50)
            futures = [
                pool.submit(
                    check, r, stop, alive, timeout, 3,
                    not bool(r.get("transport")),
                )
                for r in relays
            ]
            try:
                while len(found) < count:
                    try:
                        res = alive.get(timeout=0.5)
                    except queue.Empty:
                        if all(f.done() for f in futures) and alive.empty():
                            break
                        continue
                    if res["tcp_ms"] > 250 or res["availability"] < 100:
                        continue
                    found.append(res)
                    self._status(f"Найдено {len(found)} из {count}…")
            finally:
                stop.set()
                try:
                    pool.shutdown(wait=False, cancel_futures=True)
                except TypeError:
                    pool.shutdown(wait=False)

            found.sort(key=lambda r: (
                not (r["tls_ok"] or r["transport"]),
                -r["availability"],
                r["tcp_ms"],
            ))
            self.found = found
            Clock.schedule_once(lambda dt: self._rebuild_output())
        except Exception as e:
            err = str(e)
            Clock.schedule_once(lambda dt, msg=err: self._error(msg))

    def _status(self, text):
        Clock.schedule_once(lambda dt: setattr(self.status, "text", text))

    def _rebuild_output(self):
        lines = []
        for r in self.found:
            tls = "" if r["transport"] else (
                f" | tls {str(r['tls_ms']) + ' ms' if r['tls_ok'] else 'fail'}"
            )
            info = (
                f"# {r['country'].upper() or r['transport'] or '??'} "
                f"| avail {r['availability']}% "
                f"| tcp avg {r['tcp_ms']} ms (min {r['tcp_min_ms']}){tls}"
            )
            bridge = " ".join(x for x in [
                "Bridge",
                r["transport"],
                r["address"],
                r["fingerprint"],
                r["extra"],
            ] if x)
            lines.append(info)
            lines.append(bridge)

        for t in sorted({r["transport"] for r in self.found if r["transport"]}):
            if t == "obfs4":
                lines.append("ClientTransportPlugin obfs4 exec /usr/bin/obfs4proxy")
        lines.append("UseBridges 1")

        self.output.text = "\n".join(lines) if self.found else "Рабочих мостов не найдено."
        self.status.text = f"Готово: {len(self.found)} мостов"
        self.scan_btn.disabled = False

    def _error(self, msg):
        self.status.text = f"Ошибка: {msg}"
        self.scan_btn.disabled = False

    # --- Копирование в буфер обмена ---

    def _copy(self, text, label):
        try:
            Clipboard.copy(text)
            self.status.text = f"{label} скопировано в буфер"
        except Exception as e:
            self.status.text = f"Не удалось скопировать: {e}"

    def copy_bridges(self):
        if not self.found:
            self.status.text = "Нечего копировать"
            return
        lines = []
        for r in self.found:
            bridge = " ".join(x for x in [
                "Bridge",
                r["transport"],
                r["address"],
                r["fingerprint"],
                r["extra"],
            ] if x)
            lines.append(bridge)
        self._copy("\n".join(lines), f"{len(lines)} мостов")

    def copy_cfg(self):
        if not self.found:
            self.status.text = "Нечего копировать"
            return
        self._copy(self.output.text, "Полный конфиг")


class TorScannerApp(App):
    def build(self):
        return ScannerUI()


if __name__ == "__main__":
    TorScannerApp().run()