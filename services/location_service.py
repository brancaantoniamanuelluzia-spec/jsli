"""
DoOn Li - Serviço de Localização em Background (Android)
Corre mesmo quando o app está fechado.
Envia localização e verifica comandos remotos a cada 30 segundos.
"""

import time
import json
import sqlite3
import urllib.request
from datetime import datetime

# Importações Android
from android import AndroidService
from jnius import autoclass

Context = autoclass('android.content.Context')
LocationManager = autoclass('android.location.LocationManager')

API_BASE = "https://doonli-api.onrender.com/api"
DB_PATH = '/data/data/com.doonli.security/files/doonli.db'


def get_location_android():
    """Obtém localização GPS via Android API"""
    try:
        from android import mActivity
        lm = mActivity.getSystemService(Context.LOCATION_SERVICE)

        # Tenta GPS primeiro, depois NETWORK
        for provider in [LocationManager.GPS_PROVIDER, LocationManager.NETWORK_PROVIDER]:
            loc = lm.getLastKnownLocation(provider)
            if loc:
                return loc.getLatitude(), loc.getLongitude(), loc.getAccuracy()
    except Exception as e:
        print(f"[GPS Service] Erro: {e}")
    return None, None, None


def get_active_user():
    """Obtém utilizador activo da base de dados local"""
    try:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute("SELECT id FROM users LIMIT 1")
        row = c.fetchone()
        conn.close()
        return row[0] if row else None
    except Exception:
        return None


def save_location_local(user_id, lat, lon):
    """Guarda localização localmente (offline)"""
    try:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute("""
            INSERT INTO device_location (user_id, lat, lon, timestamp)
            VALUES (?, ?, ?, ?)
        """, (user_id, lat, lon, datetime.now().isoformat()))
        conn.commit()
        conn.close()
    except Exception as e:
        print(f"[GPS Service] Erro ao salvar: {e}")


def sync_to_server(user_id, lat, lon):
    """Envia localização ao servidor Node.js"""
    try:
        payload = json.dumps({
            'user_id': user_id,
            'lat': lat,
            'lon': lon,
            'timestamp': datetime.now().isoformat()
        }).encode()
        req = urllib.request.Request(
            f"{API_BASE}/location/update",
            data=payload,
            headers={'Content-Type': 'application/json'},
            method='POST'
        )
        urllib.request.urlopen(req, timeout=8)
        print(f"[SYNC] Localização enviada: {lat:.4f}, {lon:.4f}")
        return True
    except Exception as e:
        print(f"[SYNC] Offline: {e}")
        return False


def check_and_execute_commands(user_id):
    """Verifica comandos remotos (piscar, apagar, SMS, etc.)"""
    try:
        url = f"{API_BASE}/commands/{user_id}"
        req = urllib.request.Request(url, method='GET')
        response = urllib.request.urlopen(req, timeout=8)
        commands = json.loads(response.read())

        for cmd in commands:
            action = cmd.get('command')
            payload = cmd.get('payload', '')
            cmd_id = cmd.get('id')

            if action == 'flash':
                _flash_screen()
            elif action == 'alarm':
                _trigger_alarm()
            elif action == 'wipe':
                _wipe_data(user_id)
            elif action == 'sms_display':
                _save_sms_locally(user_id, payload)
            elif action == 'format':
                _factory_reset()

            # Marcar como executado
            _mark_executed(user_id, cmd_id)

    except Exception as e:
        print(f"[COMMANDS] Erro: {e}")


def _flash_screen():
    """Faz o ecrã piscar (visível mesmo com bloqueio)"""
    try:
        PowerManager = autoclass('android.os.PowerManager')
        from android import mActivity
        pm = mActivity.getSystemService(Context.POWER_SERVICE)
        wl = pm.newWakeLock(
            PowerManager.FULL_WAKE_LOCK | PowerManager.ACQUIRE_CAUSES_WAKEUP,
            'DoOnLi::FlashLock'
        )
        for _ in range(20):  # Pisca 20 vezes
            wl.acquire(500)
            time.sleep(0.3)
            wl.release()
        print("[FLASH] Ecrã a piscar intensamente!")
    except Exception as e:
        print(f"[FLASH] Erro: {e}")


def _trigger_alarm():
    """Toca alarme a volume máximo"""
    try:
        RingtoneManager = autoclass('android.media.RingtoneManager')
        AudioManager = autoclass('android.media.AudioManager')
        from android import mActivity
        audio = mActivity.getSystemService(Context.AUDIO_SERVICE)
        audio.setStreamVolume(
            AudioManager.STREAM_ALARM,
            audio.getStreamMaxVolume(AudioManager.STREAM_ALARM),
            0
        )
        uri = RingtoneManager.getDefaultUri(RingtoneManager.TYPE_ALARM)
        ringtone = RingtoneManager.getRingtone(mActivity, uri)
        ringtone.play()
        print("[ALARM] Alarme remoto activado!")
    except Exception as e:
        print(f"[ALARM] Erro: {e}")


def _wipe_data(user_id):
    """Apaga todos os dados do utilizador"""
    try:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute("DELETE FROM users WHERE id=?", (user_id,))
        c.execute("DELETE FROM security_codes WHERE user_id=?", (user_id,))
        c.execute("DELETE FROM intrusion_logs WHERE user_id=?", (user_id,))
        c.execute("DELETE FROM device_location WHERE user_id=?", (user_id,))
        conn.commit()
        conn.close()
        print("[WIPE] Todos os dados apagados remotamente")
    except Exception as e:
        print(f"[WIPE] Erro: {e}")


def _save_sms_locally(user_id, message):
    """Guarda SMS remoto para mostrar no ecrã bloqueado"""
    try:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute("""
            INSERT OR REPLACE INTO remote_commands (user_id, command, payload, executed)
            VALUES (?, 'sms_display', ?, 0)
        """, (user_id, message))
        conn.commit()
        conn.close()
        print(f"[SMS] Mensagem guardada: {message}")
    except Exception as e:
        print(f"[SMS] Erro: {e}")


def _factory_reset():
    """Inicia reset de fábrica (requer permissão Device Admin)"""
    try:
        DevicePolicyManager = autoclass('android.app.admin.DevicePolicyManager')
        from android import mActivity
        dpm = mActivity.getSystemService(Context.DEVICE_POLICY_SERVICE)
        dpm.wipeData(0)
    except Exception as e:
        print(f"[RESET] Erro (necessita Device Admin): {e}")


def _mark_executed(user_id, cmd_id):
    """Marca comando como executado no servidor"""
    try:
        payload = json.dumps({'cmd_id': cmd_id}).encode()
        req = urllib.request.Request(
            f"{API_BASE}/commands/executed",
            data=payload,
            headers={'Content-Type': 'application/json'},
            method='POST'
        )
        urllib.request.urlopen(req, timeout=5)
    except Exception:
        pass


# ─── LOOP PRINCIPAL DO SERVIÇO ─────────────────────────────────────────────────

def main(argument):
    print("[DoOn Li Service] Serviço GPS iniciado em background")
    service = AndroidService('DoOn Li Security', 'GPS activo · Protegido')
    service.start('service started')

    user_id = get_active_user()
    cycle = 0

    while True:
        try:
            if not user_id:
                user_id = get_active_user()

            if user_id:
                lat, lon, accuracy = get_location_android()

                if lat and lon:
                    save_location_local(user_id, lat, lon)
                    sync_to_server(user_id, lat, lon)

                # Verifica comandos a cada 30 segundos
                if cycle % 3 == 0:
                    check_and_execute_commands(user_id)

            cycle += 1
            time.sleep(10)  # Atualiza a cada 10 segundos

        except Exception as e:
            print(f"[Service] Erro no loop: {e}")
            time.sleep(30)
