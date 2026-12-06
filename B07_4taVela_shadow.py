# -*- coding: ascii -*-
import os, csv, requests
import pandas as pd
import numpy as np

FLOTA_07 = ["SOLUSDT", "PAXGUSDT", "HYPEUSDT"]
PROTO = "https" + ":" + "//"
HOST_FAPI = ".".join(["fapi", "binance", "com"])
HOST_TG = ".".join(["api", "telegram", "org"])
TG_TOKEN = os.getenv("TG_TOKEN_B07", "")
TG_CHAT = os.getenv("TG_CHAT_ID", "")

def notificar(msg):
    if TG_TOKEN and TG_CHAT:
        url = PROTO + "/".join([HOST_TG, "bot" + TG_TOKEN, "sendMessage"])
        requests.post(url, json={"chat_id": TG_CHAT, "text": msg}, timeout=10)
    print(msg)

def registrar_csv(fila):
    archivo = "historial_B07.csv"
    existe = os.path.isfile(archivo)
    with open(archivo, "a", newline="", encoding="ascii") as f:
        w = csv.writer(f)
        if not existe:
            w.writerow(["Fecha_VET", "Activo", "Direccion", "Entrada", "SL", "TP"])
        w.writerow(fila)

def obtener_velas(symbol, limit=120):
    url = PROTO + "/".join([HOST_FAPI, "fapi", "v1", "klines"])
    r = requests.get(url, params={"symbol": symbol, "interval": "15m", "limit": limit}, timeout=15)
    cols = ["ot","open","high","low","close","vol","ct","qv","nt","tb","tq","ig"]
    df = pd.DataFrame(r.json(), columns=cols)
    for c in ["open", "high", "low", "close"]:
        df[c] = df[c].astype(float)
    df["dt_vet"] = pd.to_datetime(df["ot"].astype(np.int64), unit="ms", utc=True).dt.tz_convert("Etc/GMT+4")
    tr = np.maximum(df["high"] - df["low"], np.maximum(abs(df["high"] - df["close"].shift(1)), abs(df["low"] - df["close"].shift(1))))
    df["atr"] = tr.ewm(alpha=1/14, adjust=False).mean()
    return df.iloc[:-1].reset_index(drop=True)

def evaluar_b07(symbol):
    df = obtener_velas(symbol)
    ult = df.iloc[-1]
    vet = ult["dt_vet"]
    hv = vet.hour * 60 + vet.minute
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
    registrar_csv([f_str, symbol, lado, c, sl, tp])
    msg = f"[B07-4taVela] {symbol} | {lado}\nEntrada: {c}\nSL: {sl} | TP: {tp}\nVela VET: {f_str}"
    notificar(msg)

if __name__ == "__main__":
    for sym in FLOTA_07:
        evaluar_b07(sym)
