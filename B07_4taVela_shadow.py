# -*- coding: ascii -*-
import os, csv, requests
import pandas as pd
import numpy as np

FLOTA_07 = ["SOLUSDT", "PAXGUSDT", "HYPEUSDT"]
PROTO = "https" + ":" + "//"
HOSTS = [".".join(["fapi", "binance", "com"]), ".".join(["data-api", "binance", "vision"])]
HOST_TG = ".".join(["api", "telegram", "org"])
TG_TOKEN = os.getenv("TELEGRAM_TOKEN", "")
TG_CHAT = os.getenv("TELEGRAM_CHAT_ID", "")

def notificar(msg):
    print(msg)
    if not TG_TOKEN or not TG_CHAT:
        print("[ERR] Faltan secretos TELEGRAM_TOKEN o TELEGRAM_CHAT_ID")
        return
    url = PROTO + "/".join([HOST_TG, "bot" + TG_TOKEN, "sendMessage"])
    r = requests.post(url, json={"chat_id": TG_CHAT, "text": msg}, timeout=10)
    print("[TG STATUS]", r.status_code, r.text)

def obtener_velas(symbol, limit=120):
    rutas = [["fapi", "v1", "klines"], ["api", "v3", "klines"]]
    data = None
    for h, ruta in zip(HOSTS, rutas):
        try:
            url = PROTO + "/".join([h] + ruta)
            r = requests.get(url, params={"symbol": symbol, "interval": "15m", "limit": limit}, timeout=12)
            js = r.json()
            if isinstance(js, list) and len(js) > 20:
                data = js
                break
        except Exception:
            continue
    if not data:
        return pd.DataFrame()
    cols = ["ot","open","high","low","close","vol","ct","qv","nt","tb","tq","ig"]
    df = pd.DataFrame(data, columns=cols)
    for c in ["open", "high", "low", "close"]:
        df[c] = df[c].astype(float)
    df["dt_vet"] = pd.to_datetime(df["ot"].astype(np.int64), unit="ms", utc=True).dt.tz_convert("Etc/GMT+4")
    tr = np.maximum(df["high"] - df["low"], np.maximum(abs(df["high"] - df["close"].shift(1)), abs(df["low"] - df["close"].shift(1))))
    df["atr"] = tr.ewm(alpha=1/14, adjust=False).mean()
    return df.iloc[:-1].reset_index(drop=True)

def evaluar_b07(symbol):
    df = obtener_velas(symbol)
    if df.empty or len(df) < 20:
        print(f"[WARN] Sin datos suficientes para {symbol}")
        return
    ult = df.iloc[-1]
    vet = ult["dt_vet"]
    hv = vet.hour * 60 + vet.minute
    print(f"[OK] {symbol} | Ultima vela cerrada VET: {vet.strftime('%Y-%m-%d %H:%M')} | Cierre: {ult['close']}")
    if vet.weekday() >= 5 or hv != 555:
        return
    df_hoy = df[df["dt_vet"].dt.date == vet.date()]
    min_dia = df_hoy["dt_vet"].dt.hour * 60 + df_hoy["dt_vet"].dt.minute
    caja = df_hoy[(min_dia >= 360) & (min_dia < 510)]
    if len(caja) < 10:
        return
    caja_h, caja_l = caja["high"].max(), caja["low"].min()
    mh1, ml1 = df["high"].iloc[-4:].max(), df["low"].iloc[-4:].min()
    o, c, atr = ult["open"], ult["close"], ult["atr"]
    b_arr = (mh1 > caja_h) and (c < caja_h) and (c > o)
    b_abj = (ml1 < caja_l) and (c > caja_l) and (c < o)
    if not (b_arr or b_abj):
        return
    dist = atr * 1.5
    if not (0.0030 <= (dist / c) <= 0.0300):
        return
    lado = "SHORT" if b_arr else "LONG"
    sl = round(c + dist, 4) if b_arr else round(c - dist, 4)
    tp = round(c - dist * 2.8, 4) if b_arr else round(c + dist * 2.8, 4)
    f_str = vet.strftime("%Y-%m-%d %H:%M")
    msg = f"[B07-4taVela] {symbol} | {lado}\nEntrada: {c}\nSL: {sl} | TP: {tp}\nVela VET: {f_str}"
    notificar(msg)

if __name__ == "__main__":
    for sym in FLOTA_07:
        evaluar_b07(sym)
    if os.getenv("GITHUB_EVENT_NAME") == "workflow_dispatch":
        notificar("[B07-4taVela] Test de conexion exitoso. Listo para lunes 09:30 VET.")
