# -*- coding: ascii -*-
import os, json, math, requests
import pandas as pd
import numpy as np

FLOTA_07 = ["SOLUSDT", "PAXGUSDT", "HYPEUSDT"]
REGLAS = {
    "SOLUSDT":  {"step": 0.1,   "min_q": 0.1,   "min_n": 5.0},
    "PAXGUSDT": {"step": 0.001, "min_q": 0.001, "min_n": 5.0},
    "HYPEUSDT": {"step": 0.01,  "min_q": 0.01,  "min_n": 5.0}
}
PROTO = "https" + ":" + "//"
HOSTS = [".".join(["fapi", "binance", "com"]), ".".join(["data-api", "binance", "vision"])]
HOST_TG = ".".join(["api", "telegram", "org"])
TG_TOKEN = os.getenv("TELEGRAM_TOKEN", "").strip()
TG_CHAT = os.getenv("TELEGRAM_CHAT_ID", "").strip()

def notificar(msg):
    print(msg)
    if not TG_TOKEN or not TG_CHAT:
        print("[ERR] Faltan secretos TELEGRAM_TOKEN o TELEGRAM_CHAT_ID")
        return
    url = PROTO + "/".join([HOST_TG, "bot" + TG_TOKEN, "sendMessage"])
    try:
        r = requests.post(url, json={"chat_id": TG_CHAT, "text": msg, "parse_mode": "Markdown"}, timeout=12)
        print("[TG STATUS]", r.status_code)
    except Exception as e:
        print("[TG ERR]", e)

def cargar_estado():
    if os.path.exists("estado_bot.json"):
        try:
            with open("estado_bot.json", "r") as f:
                return json.load(f)
        except Exception:
            pass
    return {"balance": 100.00, "ultimas_velas": {}, "posiciones": {}, "historial": []}

def guardar_estado(st):
    with open("estado_bot.json", "w") as f:
        json.dump(st, f, indent=2)
    if st["historial"]:
        pd.DataFrame(st["historial"]).to_csv("historial_trades.csv", index=False)

def ajustar_lote(sym, qty_t, precio):
    r = REGLAS[sym]
    qty = round(math.floor(qty_t / r["step"]) * r["step"], 6)
    return qty if (qty >= r["min_q"] and (qty * precio) >= r["min_n"]) else 0.0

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
    df["ot"] = df["ot"].astype(np.int64)
    df["dt_vet"] = pd.to_datetime(df["ot"], unit="ms", utc=True).dt.tz_convert("Etc/GMT+4")
    tr = np.maximum(df["high"] - df["low"], np.maximum(abs(df["high"] - df["close"].shift(1)), abs(df["low"] - df["close"].shift(1))))
    df["atr"] = tr.ewm(alpha=1/14, adjust=False).mean()
    return df.iloc[:-1].reset_index(drop=True)

def evaluar_b07(symbol, st):
    df = obtener_velas(symbol)
    if df.empty or len(df) < 20:
        print(f"[WARN] Sin datos suficientes para {symbol}")
        return
    ult = df.iloc[-1]
    ult_ms = int(ult["ot"])
    if ult_ms <= st.get("ultimas_velas", {}).get(symbol, 0):
        print(f"[SKIP] {symbol} vela ya procesada: {ult_ms}")
        return

    vet = ult["dt_vet"]
    h_vet = vet.strftime("%Y-%m-%d %H:%M")
    h_tv = (vet + pd.Timedelta(minutes=15)).strftime("%Y-%m-%d %H:%M")
    print(f"[OK] {symbol} | Ultima vela cerrada VET: {h_vet} | Cierre: {ult['close']}")

    # 1. Gestion de posicion abierta (TP / SL / 48h)
    if symbol in st["posiciones"]:
        p = st["posiciones"][symbol]
        p["barras"] += 1
        cerrar, xp, mot = False, float(ult["close"]), ""
        if p["dir"] == "LONG":
            if ult["low"] <= p["sl"]: cerrar, xp, mot = True, p["sl"], "SL"
            elif ult["high"] >= p["tp"]: cerrar, xp, mot = True, p["tp"], "TP"
            elif p["barras"] >= 192: cerrar, xp, mot = True, float(ult["close"]), "48h"
        else:
            if ult["high"] >= p["sl"]: cerrar, xp, mot = True, p["sl"], "SL"
            elif ult["low"] <= p["tp"]: cerrar, xp, mot = True, p["tp"], "TP"
            elif p["barras"] >= 192: cerrar, xp, mot = True, float(ult["close"]), "48h"
        if cerrar:
            bruto = (xp - p["ep"]) * p["qty"] if p["dir"] == "LONG" else (p["ep"] - xp) * p["qty"]
            neto = bruto - ((p["qty"] * p["ep"] + p["qty"] * xp) * 0.0003)
            st["balance"] = round(st["balance"] + neto, 2)
            st["historial"].append({"Activo": symbol, "Dir": p["dir"], "Entrada": p["tin"],
                                    "Salida": h_vet, "Motivo": mot, "PyG": round(neto, 2), "Balance": st["balance"]})
            del st["posiciones"][symbol]
            notificar(f"[CIERRE] *BOT 07 ({symbol})*\nMotivo: `{mot}` | PyG: `${neto:+.2f}`\nBalance Shadow: `${st['balance']:.2f}`\nVela VET: `{h_vet}` (TV: `{h_tv}`)")

    # 2. Evaluacion de gatillo 09:15 VET (cierre 09:30 VET, Lun-Vie)
    hv = vet.hour * 60 + vet.minute
    if vet.weekday() < 5 and hv == 555 and symbol not in st["posiciones"] and st["balance"] > 15.0:
        df_hoy = df[df["dt_vet"].dt.date == vet.date()]
        min_dia = df_hoy["dt_vet"].dt.hour * 60 + df_hoy["dt_vet"].dt.minute
        caja = df_hoy[(min_dia >= 360) & (min_dia < 510)]
        if len(caja) >= 10:
            caja_h, caja_l = caja["high"].max(), caja["low"].min()
            mh1, ml1 = df["high"].iloc[-4:].max(), df["low"].iloc[-4:].min()
            o, c, atr = float(ult["open"]), float(ult["close"]), float(ult["atr"])
            b_arr = (mh1 > caja_h) and (c < caja_h) and (c > o)
            b_abj = (ml1 < caja_l) and (c > caja_l) and (c < o)
            if b_arr or b_abj:
                dist = atr * 1.5
                if 0.0030 <= (dist / c) <= 0.0300:
                    lado = "SHORT" if b_arr else "LONG"
                    sl = round(c + dist, 4) if b_arr else round(c - dist, 4)
                    tp = round(c - dist * 2.8, 4) if b_arr else round(c + dist * 2.8, 4)
                    qty = ajustar_lote(symbol, min((st["balance"] * 0.0075) / dist, (st["balance"] * 10.0) / c), c)
                    if qty > 0:
                        st["posiciones"][symbol] = {"dir": lado, "ep": c, "sl": sl, "tp": tp, "qty": qty, "tin": h_vet, "barras": 0}
                        notificar(f"[ENTRADA] *BOT 07 - {symbol}*\nLado: *{lado}* (`4taVela`)\nPrecio: `{c:.4f}` | SL: `{sl:.4f}` | TP: `{tp:.4f}`\nVela Gatillo VET: `{h_vet}` | *Hora TV: `{h_tv}`*")

    st.setdefault("ultimas_velas", {})[symbol] = ult_ms

if __name__ == "__main__":
    st = cargar_estado()
    for sym in FLOTA_07:
        evaluar_b07(sym, st)
    guardar_estado(st)
    if os.getenv("GITHUB_EVENT_NAME") == "workflow_dispatch":
        notificar(f"[B07-4taVela] Test Shadow exitoso. Balance: `${st['balance']:.2f}`.")
