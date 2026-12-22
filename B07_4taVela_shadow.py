import os, json, math, time, requests
import pandas as pd
import numpy as np

ACTIVOS = ["OPUSDT", "AVAXUSDT", "SOLUSDT", "ATOMUSDT", "LTCUSDT"]
REGLAS = {
    "OPUSDT":   {"step": 0.1,  "min_q": 0.1,  "min_n": 5.0},
    "AVAXUSDT": {"step": 0.1,  "min_q": 0.1,  "min_n": 5.0},
    "SOLUSDT":  {"step": 0.01, "min_q": 0.01, "min_n": 5.0},
    "ATOMUSDT": {"step": 0.1,  "min_q": 0.1,  "min_n": 5.0},
    "LTCUSDT":  {"step": 0.01, "min_q": 0.01, "min_n": 5.0}
}
PROTO = "https" + ":" + "//"

def enviar_telegram(msg):
    tk = os.getenv("TELEGRAM_TOKEN", "").strip()
    cid = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if tk and cid:
        url = PROTO + "/".join(["api.telegram.org", "bot" + tk, "sendMessage"])
        for intento in range(3):
            try:
                requests.post(url, json={"chat_id": cid, "text": msg, "parse_mode": "Markdown"}, timeout=15)
                break
            except Exception as e:
                print(f"Error Telegram (intento {intent + 1}):", e)
                time.sleep(2)

def cargar_estado():
    if os.path.exists("estado_bot.json"):
        try:
            with open("estado_bot.json", "r") as f:
                return json.load(f)
        except Exception:
            pass
    return {"balance": 60.00, "ultimas_velas": {}, "posiciones": {}, "historial": []}

def guardar_estado(st):
    with open("estado_bot.json", "w") as f:
        json.dump(st, f, indent=2)
    if st["historial"]:
        pd.DataFrame(st["historial"]).to_csv("historial_trades.csv", index=False)

def ajustar_lote(sym, qty_t, precio):
    r = REGLAS[sym]
    qty = round(math.floor(qty_t / r["step"]) * r["step"], 6)
    return qty if (qty >= r["min_q"] and (qty * precio) >= r["min_n"]) else 0.0

def descargar_futuros_15m(sym, limite=1000):
    try:
        contrato = sym.replace("USDT", "_USDT")
        url_g = PROTO + "/".join(["api.gateio.ws", "api", "v4", "futures", "usdt", "candlesticks"])
        r = requests.get(url_g, params={"contract": contrato, "interval": "15m", "limit": min(limite, 1000)}, timeout=15)
        if r.status_code == 200:
            lista = r.json()
            if lista and len(lista) > 50:
                df = pd.DataFrame(lista)[["t", "o", "h", "l", "c", "v"]].iloc[:-1].reset_index(drop=True)
                df.columns = ["ot", "open", "high", "low", "close", "vol"]
                for col in ["open", "high", "low", "close", "vol"]:
                    df[col] = df[col].astype(float)
                df["ot"] = (df["ot"].astype(np.int64)) * 1000
                return preparar_datos(df)
        else:
            print(f"[WARN] {contrato} HTTP {r.status_code}")
    except Exception as e:
        print(f"[ERR] {sym}: {e}")
    return pd.DataFrame()

def preparar_datos(df):
    df["dt_vet"] = pd.to_datetime(df["ot"], unit="ms", utc=True).dt.tz_convert("Etc/GMT+4")
    tr = np.maximum(df["high"]-df["low"], np.maximum(abs(df["high"]-df["close"].shift(1)), abs(df["low"]-df["close"].shift(1))))
    df["atr"] = tr.ewm(alpha=1/14, adjust=False).mean()
    return df.dropna().reset_index(drop=True)

def evaluar_b07_short_hasta(df, idx_fin):
    sub = df.iloc[:idx_fin + 1]
    ult = sub.iloc[-1]
    vet = ult["dt_vet"]
    hv = vet.hour * 60 + vet.minute
    if vet.weekday() >= 5 or hv != 555:
        return None
    df_hoy = sub[sub["dt_vet"].dt.date == vet.date()]
    min_dia = df_hoy["dt_vet"].dt.hour * 60 + df_hoy["dt_vet"].dt.minute
    caja = df_hoy[(min_dia >= 360) & (min_dia < 510)]
    if len(caja) < 10:
        return None
    caja_h = float(caja["high"].max())
    mh1 = float(sub["high"].iloc[-4:].max())
    o, c, atr = float(ult["open"]), float(ult["close"]), float(ult["atr"])
    if (mh1 > caja_h) and (c < caja_h) and (c > o):
        dist = atr * 1.5
        if 0.0030 <= (dist / c) <= 0.0300:
            return ("SHORT", c, round(c + dist, 4), round(c - dist * 2.8, 4), dist)
    return None

def ejecutar_ciclo():
    st = cargar_estado()
    for sym in ACTIVOS:
        df = descargar_futuros_15m(sym, 1000)
        if df.empty or len(df) < 20: continue
        ult_registrada = st.get("ultimas_velas", {}).get(sym, 0)
        if ult_registrada == 0:
            indices_nuevos = [len(df) - 1]
        else:
            indices_nuevos = [idx for idx in range(15, len(df)) if int(df["ot"].iloc[idx]) > ult_registrada]
        if not indices_nuevos: continue

        for idx in indices_nuevos:
            vela = df.iloc[idx]
            ult_ms = int(vela["ot"])
            h_vet = vela["dt_vet"].strftime("%Y-%m-%d %H:%M")
            h_tv = (vela["dt_vet"] + pd.Timedelta(minutes=15)).strftime("%Y-%m-%d %H:%M")
            if sym in st["posiciones"]:
                p = st["posiciones"][sym]
                p["barras"] = p.get("barras", 0) + 1
                cerrar, xp, mot = False, float(vela["close"]), ""
                if vela["high"] >= p["sl"]: cerrar, xp, mot = True, p["sl"], "SL"
                elif vela["low"] <= p["tp"]: cerrar, xp, mot = True, p["tp"], "TP"
                elif p["barras"] >= 192: cerrar, xp, mot = True, float(vela["close"]), "48h"
                if cerrar:
                    neto = ((p["ep"] - xp) * p["qty"]) - ((p["qty"] * p["ep"] + p["qty"] * xp) * 0.0005)
                    st["balance"] = round(st["balance"] + neto, 2)
                    st["historial"].append({"Activo": sym, "Dir": "SHORT", "Entrada": p["tin"], "Salida": h_vet, "Motivo": mot, "PyG": round(neto, 2), "Balance": st["balance"]})
                    del st["posiciones"][sym]
                    enviar_telegram(f"[CIERRE] *BOT 07 ({sym})*\nMotivo: `{mot}` | PyG: `${neto:+.2f}`\nBalance: `${st['balance']:.2f}` | VET: `{h_vet}`")
            sen = evaluar_b07_short_hasta(df, idx)
            if sen is not None and sym not in st["posiciones"] and st["balance"] > 10.0:
                _, c, sl, tp, dist = sen
                qty = ajustar_lote(sym, min((st["balance"] * 0.0060) / dist, (st["balance"] * 10.0) / c), c)
                if qty > 0:
                    st["posiciones"][sym] = {"dir": "SHORT", "ep": c, "sl": sl, "tp": tp, "qty": qty, "tin": h_vet, "barras": 0}
                    enviar_telegram(f"[ENTRADA] *BOT 07 - {sym}*\nLado: *SHORT* (`Caja 4ta Vela`)\nPrecio: `{c:.4f}` | SL: `{sl:.4f}` | TP: `{tp:.4f}`\nVET: `{h_vet}` | *TV: `{h_tv}`*")
            st.setdefault("ultimas_velas", {})[sym] = ult_ms
    guardar_estado(st)
    if os.getenv("GITHUB_EVENT_NAME") == "workflow_dispatch":
        enviar_telegram(f"[B07-Futuros] Test Shadow OK. Balance: `${st['balance']:.2f}`.")

if __name__ == "__main__":
    ejecutar_ciclo()
