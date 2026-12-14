
from __future__ import annotations

import logging
import threading
import uuid
import zipfile

from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, FileResponse
from pydantic import BaseModel, Field
from yt_dlp import YoutubeDL


# ==========================================================
# CONFIGURACION
# ==========================================================

BASE_DIR = Path(__file__).resolve().parent
DOWNLOAD_DIR = BASE_DIR / "downloads"
LOG_DIR = BASE_DIR / "logs"

DOWNLOAD_DIR.mkdir(exist_ok=True)
LOG_DIR.mkdir(exist_ok=True)

logging.basicConfig(
    filename=LOG_DIR / "music_downloader.log",
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s"
)

app = FastAPI(
    title="Music Downloader Pro",
    version="1.0.0"
)

jobs = {}
jobs_lock = threading.Lock()

ALLOWED_DOMAINS = {
    "youtube.com",
    "youtu.be",
    "soundcloud.com",
    "bandcamp.com",
}

QUALITIES = {"128", "192", "256", "320"}


# ==========================================================
# VALIDACION DE URL
# ==========================================================

def validate_url(url: str):

    try:
        parsed = urlparse(url)
        hostname = (parsed.hostname or "").lower().rstrip(".")

        if parsed.scheme != "https":
            raise ValueError("Solo se permiten URL HTTPS")

        if parsed.username or parsed.password:
            raise ValueError("URL con credenciales no permitida")

        if parsed.port not in (None, 443):
            raise ValueError("Puerto no permitido")

        allowed = any(
            hostname == domain or hostname.endswith("." + domain)
            for domain in ALLOWED_DOMAINS
        )

        if not allowed:
            raise ValueError("Plataforma no permitida")

    except ValueError as exc:
        raise HTTPException(400, str(exc))


# ==========================================================
# MODELO DE SOLICITUD
# ==========================================================

class DownloadRequest(BaseModel):

    url: str = Field(min_length=10, max_length=2048)

    quality: str = Field(default="192")

    mode: str = Field(default="auto")


# ==========================================================
# ACTUALIZAR ESTADO
# ==========================================================

def update_job(job_id, **data):

    with jobs_lock:

        if job_id in jobs:
            jobs[job_id].update(data)


# ==========================================================
# MOTOR DE DESCARGA
# ==========================================================

def download_worker(job_id, url, quality, mode):

    output_dir = DOWNLOAD_DIR / job_id
    output_dir.mkdir(parents=True, exist_ok=True)

    def progress_hook(data):

        if data["status"] == "downloading":

            downloaded = data.get("downloaded_bytes", 0)
            total = (
                data.get("total_bytes")
                or data.get("total_bytes_estimate")
                or 0
            )

            percent = (
                round(downloaded / total * 100, 1)
                if total else 0
            )

            update_job(
                job_id,
                status="downloading",
                progress=percent,
                speed=data.get("_speed_str", ""),
                eta=data.get("_eta_str", "")
            )

        elif data["status"] == "finished":

            update_job(
                job_id,
                status="processing",
                progress=100,
                message="Convirtiendo audio..."
            )

    try:

        update_job(
            job_id,
            status="starting",
            message="Iniciando descarga"
        )

        options = {

            "format": "bestaudio/best",

            "outtmpl": str(
                output_dir /
                "%(playlist_title|Individual)s" /
                "%(uploader|Desconocido)s" /
                "%(album|Sin_album)s" /
                "%(title)s.%(ext)s"
            ),

            "paths": {
                "home": str(output_dir)
            },

            "noplaylist": mode == "single",

            "ignoreerrors": True,

            "windowsfilenames": True,

            "trim_file_name": 180,

            "embedmetadata": True,

            "postprocessors": [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "mp3",
                    "preferredquality": quality
                }
            ],

            "progress_hooks": [progress_hook],

            "quiet": True,

            "no_warnings": False,

            "logger": logging.getLogger("yt_dlp"),

            "retries": 3,

            "fragment_retries": 3,

            "socket_timeout": 30,

        }

        with YoutubeDL(options) as ydl:
            ydl.download([url])

        # Localizar los MP3 generados
        audio_files = list(output_dir.rglob("*.mp3"))

        if not audio_files:
            raise RuntimeError(
                "No se encontraron archivos MP3. "
                "Verifica la URL y los permisos de acceso."
            )

        # Crear ZIP
        zip_path = DOWNLOAD_DIR / f"{job_id}.zip"

        with zipfile.ZipFile(
            zip_path,
            "w",
            compression=zipfile.ZIP_DEFLATED
        ) as archive:

            for file in audio_files:

                archive.write(
                    file,
                    file.relative_to(output_dir)
                )

        update_job(
            job_id,
            status="completed",
            progress=100,
            total=len(audio_files),
            message="Descarga finalizada",
            file=f"/api/jobs/{job_id}/file"
        )

        logging.info(
            "Trabajo %s completado: %s archivos",
            job_id,
            len(audio_files)
        )

    except Exception as exc:

        logging.exception("Error en trabajo %s", job_id)

        update_job(
            job_id,
            status="error",
            message=str(exc)
        )


# ==========================================================
# PAGINA WEB
# ==========================================================

HTML = r"""
<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">

<title>Music Downloader Pro</title>

<style>

* {
    box-sizing: border-box;
}

body {
    margin: 0;
    background: #0b1020;
    color: #f1f5f9;
    font-family: Inter, Segoe UI, sans-serif;
}

.container {
    max-width: 950px;
    margin: 65px auto;
    padding: 20px;
}

.header {
    margin-bottom: 35px;
}

.header h1 {
    font-size: 34px;
    margin-bottom: 8px;
}

.header span {
    color: #38bdf8;
}

.header p {
    color: #94a3b8;
}

.card {
    background: #151d30;
    border: 1px solid #26344d;
    border-radius: 18px;
    padding: 28px;
    margin-bottom: 22px;
}

label {
    display: block;
    margin-bottom: 9px;
    color: #cbd5e1;
    font-size: 14px;
}

input, select {
    width: 100%;
    padding: 15px;
    border-radius: 10px;
    border: 1px solid #34445f;
    background: #0b1427;
    color: white;
    outline: none;
    margin-bottom: 20px;
}

input:focus, select:focus {
    border-color: #38bdf8;
}

button {
    border: none;
    border-radius: 10px;
    padding: 15px 22px;
    cursor: pointer;
    font-weight: bold;
    background: #0284c7;
    color: white;
    width: 100%;
    font-size: 15px;
}

button:hover {
    background: #0369a1;
}

button:disabled {
    opacity: .5;
    cursor: not-allowed;
}

.grid {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 18px;
}

.progress {
    width: 100%;
    height: 10px;
    background: #273449;
    border-radius: 20px;
    overflow: hidden;
    margin: 15px 0;
}

.progress-bar {
    height: 100%;
    width: 0%;
    background: #22c55e;
    transition: width .3s;
}

.status {
    color: #94a3b8;
    font-size: 14px;
}

.download-link {
    display: none;
    text-align: center;
    margin-top: 20px;
    padding: 15px;
    border-radius: 10px;
    background: #166534;
    color: white;
    text-decoration: none;
}

.footer {
    text-align: center;
    color: #64748b;
    font-size: 12px;
    margin-top: 30px;
}

@media(max-width: 650px) {
    .grid {
        grid-template-columns: 1fr;
        gap: 0;
    }

    .container {
        margin-top: 20px;
    }

    .header h1 {
        font-size: 27px;
    }
}

</style>
</head>

<body>

<div class="container">

    <div class="header">

        <h1>Music <span>Downloader</span> Pro</h1>

        <p>
            Descarga y organiza tu biblioteca musical.
        </p>

    </div>

    <div class="card">

        <h2>Nueva descarga</h2>

        <form id="downloadForm">

            <label>URL del contenido</label>

            <input
                id="url"
                type="url"
                placeholder="https://www.youtube.com/..."
                required
            >

            <div class="grid">

                <div>

                    <label>Tipo de descarga</label>

                    <select id="mode">

                        <option value="auto">
                            Automático
                        </option>

                        <option value="single">
                            Canción individual
                        </option>

                        <option value="playlist">
                            Lista de reproducción
                        </option>

                    </select>

                </div>

                <div>

                    <label>Calidad MP3</label>

                    <select id="quality">

                        <option value="128">128 kbps</option>
                        <option value="192" selected>192 kbps</option>
                        <option value="256">256 kbps</option>
                        <option value="320">320 kbps</option>

                    </select>

                </div>

            </div>

            <button id="submitBtn" type="submit">
                Iniciar descarga
            </button>

        </form>

    </div>

    <div class="card" id="statusCard" style="display:none">

        <h2>Estado del proceso</h2>

        <div class="status" id="status">
            Preparando...
        </div>

        <div class="progress">

            <div class="progress-bar" id="progressBar"></div>

        </div>

        <p class="status" id="details"></p>

        <a
            class="download-link"
            id="downloadLink"
            href="#"
        >
            Descargar archivos ZIP
        </a>

    </div>

    <div class="footer">
        MUSIC DOWNLOADER PRO · LOCAL EDITION
    </div>

</div>

<script>

const form = document.getElementById("downloadForm");

const button = document.getElementById("submitBtn");

let polling = null;

form.addEventListener("submit", async (event) => {

    event.preventDefault();

    button.disabled = true;

    button.textContent = "Procesando...";

    document.getElementById("statusCard").style.display = "block";

    document.getElementById("downloadLink").style.display = "none";

    document.getElementById("progressBar").style.width = "0%";

    try {

        const response = await fetch("/api/download", {

            method: "POST",

            headers: {
                "Content-Type": "application/json"
            },

            body: JSON.stringify({

                url: document.getElementById("url").value,

                quality: document.getElementById("quality").value,

                mode: document.getElementById("mode").value

            })

        });

        const data = await response.json();

        if (!response.ok) {
            throw new Error(data.detail || "Error al iniciar");
        }

        pollStatus(data.job_id);

    } catch (error) {

        document.getElementById("status").textContent = error.message;

        button.disabled = false;

        button.textContent = "Iniciar descarga";

    }

});


async function pollStatus(jobId) {

    if (polling) {
        clearInterval(polling);
    }

    async function check() {

        try {

            const response = await fetch(`/api/jobs/${jobId}`);

            const data = await response.json();

            if (!response.ok) {
                throw new Error(data.detail || "Error consultando trabajo");
            }

            document.getElementById("status").textContent =
                data.message || data.status;

            document.getElementById("progressBar").style.width =
                `${data.progress || 0}%`;

            document.getElementById("details").textContent =
                `Estado: ${data.status} | Progreso: ${data.progress || 0}%`;

            if (data.status === "completed") {

                clearInterval(polling);

                const link = document.getElementById("downloadLink");

                link.href = data.file;

                link.style.display = "block";

                button.disabled = false;

                button.textContent = "Iniciar otra descarga";

            }

            if (data.status === "error") {

                clearInterval(polling);

                button.disabled = false;

                button.textContent = "Reintentar";

            }

        } catch (error) {

            clearInterval(polling);

            document.getElementById("status").textContent =
                error.message;

            button.disabled = false;

            button.textContent = "Reintentar";

        }

    }

    await check();

    polling = setInterval(check, 2000);

}

</script>

</body>
</html>
"""


# ==========================================================
# ENDPOINTS
# ==========================================================

@app.get("/", response_class=HTMLResponse)
def home():

    return HTML


@app.post("/api/download")
def create_download(request: DownloadRequest):

    validate_url(request.url)

    if request.quality not in QUALITIES:
        raise HTTPException(400, "Calidad no permitida")

    if request.mode not in {"auto", "single", "playlist"}:
        raise HTTPException(400, "Modo no permitido")

    job_id = str(uuid.uuid4())

    with jobs_lock:

        jobs[job_id] = {
            "status": "queued",
            "progress": 0,
            "message": "Trabajo en cola"
        }

    mode = request.mode

    if mode == "auto":
        mode = "auto"

    thread = threading.Thread(
        target=download_worker,
        args=(
            job_id,
            request.url,
            request.quality,
            mode
        ),
        daemon=True
    )

    thread.start()

    return {
        "job_id": job_id,
        "status": "queued"
    }


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str):

    with jobs_lock:

        job = jobs.get(job_id)

        if not job:
            raise HTTPException(404, "Trabajo no encontrado")

        return dict(job)


@app.get("/api/jobs/{job_id}/file")
def get_file(job_id: str):

    with jobs_lock:

        job = jobs.get(job_id)

        if not job or job.get("status") != "completed":
            raise HTTPException(404, "Archivo no disponible")

    file_path = DOWNLOAD_DIR / f"{job_id}.zip"

    if not file_path.is_file():
        raise HTTPException(404, "Archivo no encontrado")

    return FileResponse(
        path=file_path,
        filename=f"musica_{job_id[:8]}.zip",
        media_type="application/zip"
    )


# ==========================================================
# EJECUCION
# ==========================================================

if __name__ == "__main__":

    import uvicorn

    uvicorn.run(
        app,
        host="127.0.0.1",
        port=8000,
        reload=False
    )
