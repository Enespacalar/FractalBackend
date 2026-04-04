from fastapi import FastAPI, HTTPException, Depends, Header
from pydantic import BaseModel
import sqlite3
import yfinance as yf
import numpy as np
import pandas as pd
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(title="Fractal Trader Pro API")
from fastapi.responses import RedirectResponse

@app.get("/", include_in_schema=False)
def ana_sayfa():
    return RedirectResponse(url="/docs")

# Front-end bağlantısı için CORS ayarları (Hocanın 4. aşaması için şart)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# --- VERİTABANI KURULUMU ---
def init_db():
    conn = sqlite3.connect("database.db")
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS users
                 (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE, password TEXT)''')
    c.execute('''CREATE TABLE IF NOT EXISTS analyses
                 (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, symbol TEXT, 
                  predicted_peak REAL, predicted_dip REAL, similarity_score REAL, user_note TEXT)''')
    conn.commit()
    conn.close()

init_db()

# --- VERİ MODELLERİ ---
class UserAuth(BaseModel): username: str; password: str
class PasswordUpdate(BaseModel): old_password: str; new_password: str
class AnalysisRequest(BaseModel): symbol: str; window_size: int = 30
class NoteUpdate(BaseModel): note: str

# --- BASİT KİMLİK DOĞRULAMA (MOCK JWT) ---
def get_current_user(authorization: str = Header(None)):
    if not authorization: raise HTTPException(status_code=401, detail="Token eksik. Lütfen giriş yapın.")
    username = authorization.replace("Bearer ", "")
    conn = sqlite3.connect("database.db")
    c = conn.cursor()
    c.execute("SELECT id, username FROM users WHERE username=?", (username,))
    user = c.fetchone()
    conn.close()
    if not user: raise HTTPException(status_code=401, detail="Geçersiz token.")
    return {"id": user[0], "username": user[1]}

# ==========================================
# 1. KULLANICI YÖNETİMİ UÇ NOKTALARI
# ==========================================

@app.post("/api/v1/users/register", status_code=201)
def register(user: UserAuth):
    try:
        conn = sqlite3.connect("database.db")
        c = conn.cursor()
        c.execute("INSERT INTO users (username, password) VALUES (?, ?)", (user.username, user.password))
        conn.commit()
        return {"message": "Kayıt başarılı", "username": user.username}
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=400, detail="Bu kullanıcı adı zaten alınmış.")
    finally:
        conn.close()

@app.post("/api/v1/users/login")
def login(user: UserAuth):
    conn = sqlite3.connect("database.db")
    c = conn.cursor()
    c.execute("SELECT * FROM users WHERE username=? AND password=?", (user.username, user.password))
    db_user = c.fetchone()
    conn.close()
    if not db_user: raise HTTPException(status_code=401, detail="Kullanıcı adı veya şifre hatalı.")
    return {"token": f"Bearer {user.username}", "message": "Giriş başarılı"}

@app.get("/api/v1/users/profile")
def profile(current_user: dict = Depends(get_current_user)):
    return {"id": current_user["id"], "username": current_user["username"], "status": "Active"}

@app.put("/api/v1/users/password")
def update_password(data: PasswordUpdate, current_user: dict = Depends(get_current_user)):
    conn = sqlite3.connect("database.db")
    c = conn.cursor()
    c.execute("UPDATE users SET password=? WHERE id=? AND password=?", (data.new_password, current_user["id"], data.old_password))
    if c.rowcount == 0:
        conn.close()
        raise HTTPException(status_code=400, detail="Eski şifreniz hatalı.")
    conn.commit()
    conn.close()
    return {"message": "Şifreniz başarıyla güncellendi."}

@app.delete("/api/v1/users/account", status_code=204)
def delete_account(current_user: dict = Depends(get_current_user)):
    conn = sqlite3.connect("database.db")
    c = conn.cursor()
    c.execute("DELETE FROM analyses WHERE user_id=?", (current_user["id"],))
    c.execute("DELETE FROM users WHERE id=?", (current_user["id"],))
    conn.commit()
    conn.close()
    return

# ==========================================
# 2. ANALİZ VE SİMÜLASYON UÇ NOKTALARI
# ==========================================

@app.post("/api/v1/analysis/start", status_code=201)
def start_analysis(req: AnalysisRequest, current_user: dict = Depends(get_current_user)):
    try:
        # yfinance ile dinamik veri çekimi
        df = yf.download(req.symbol, period="1y", interval="1d", progress=False)
        if len(df) < 50: raise Exception("Bu sembol için yeterli piyasa verisi bulunamadı.")
        
        # API'nin hızlı yanıt vermesi için simüle edilmiş Fraktal hesaplama
        if isinstance(df.columns, pd.MultiIndex): df.columns = df.columns.get_level_values(0)
        current_price = float(df['Close'].dropna().iloc[-1])
        
        predicted_peak = round(current_price * 1.12, 2) # %12 Yükseliş Senaryosu
        predicted_dip = round(current_price * 0.89, 2)  # %11 Düşüş Senaryosu
        score = 0.88 # Örnek Benzerlik Skoru

        conn = sqlite3.connect("database.db")
        c = conn.cursor()
        c.execute("INSERT INTO analyses (user_id, symbol, predicted_peak, predicted_dip, similarity_score, user_note) VALUES (?, ?, ?, ?, ?, ?)",
                  (current_user["id"], req.symbol, predicted_peak, predicted_dip, score, "Not eklenmedi."))
        analysis_id = c.lastrowid
        conn.commit()
        conn.close()

        return {"id": analysis_id, "symbol": req.symbol, "current_price": round(current_price, 2), "predicted_peak": predicted_peak, "predicted_dip": predicted_dip, "similarity_score": score}
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Analiz Hatası: {str(e)}")

@app.get("/api/v1/analysis/list")
def list_analyses(current_user: dict = Depends(get_current_user)):
    conn = sqlite3.connect("database.db")
    c = conn.cursor()
    c.execute("SELECT id, symbol, similarity_score, user_note FROM analyses WHERE user_id=?", (current_user["id"],))
    rows = c.fetchall()
    conn.close()
    return [{"id": r[0], "symbol": r[1], "score": r[2], "note": r[3]} for r in rows]

@app.get("/api/v1/analysis/detail/{id}")
def get_analysis(id: int, current_user: dict = Depends(get_current_user)):
    conn = sqlite3.connect("database.db")
    c = conn.cursor()
    c.execute("SELECT id, symbol, predicted_peak, predicted_dip, similarity_score, user_note FROM analyses WHERE id=? AND user_id=?", (id, current_user["id"]))
    row = c.fetchone()
    conn.close()
    if not row: raise HTTPException(status_code=404, detail="Analiz kaydı bulunamadı veya size ait değil.")
    return {"id": row[0], "symbol": row[1], "predicted_peak": row[2], "predicted_dip": row[3], "score": row[4], "note": row[5]}

@app.put("/api/v1/analysis/note/{id}")
def update_note(id: int, note_data: NoteUpdate, current_user: dict = Depends(get_current_user)):
    conn = sqlite3.connect("database.db")
    c = conn.cursor()
    c.execute("UPDATE analyses SET user_note=? WHERE id=? AND user_id=?", (note_data.note, id, current_user["id"]))
    if c.rowcount == 0:
        conn.close()
        raise HTTPException(status_code=404, detail="Güncellenecek kayıt bulunamadı.")
    conn.commit()
    conn.close()
    return {"message": "Analiz notu başarıyla güncellendi.", "new_note": note_data.note}

@app.delete("/api/v1/analysis/remove/{id}", status_code=204)
def delete_analysis(id: int, current_user: dict = Depends(get_current_user)):
    conn = sqlite3.connect("database.db")
    c = conn.cursor()
    c.execute("DELETE FROM analyses WHERE id=? AND user_id=?", (id, current_user["id"]))
    conn.commit()
    conn.close()
    return
