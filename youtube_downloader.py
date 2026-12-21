import json
import os
import re
import shutil
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import Radiobutton, StringVar, filedialog, messagebox, scrolledtext

import yt_dlp

from updater import check_for_updates_async

# 앱 버전 및 GitHub 배포 저장소 (자동 업데이트 확인용)
APP_VERSION = "1.2.1"
GITHUB_REPO = "ygywam/youtube-downloader"

COLORS = {
    "bg": "#FFF9F5",
    "text": "#555555",
    "input_bg": "#FFFFFF",
    "btn_primary": "#FFB7B2",
    "btn_secondary": "#B5EAD7",
    "highlight": "#FF9AA2",
}

FONT_MAIN = ("맑은 고딕", 10)
FONT_BOLD = ("맑은 고딕", 10, "bold")
FONT_TITLE = ("맑은 고딕", 12, "bold")

is_cancelled = False

# GUI 위젯 참조 (main() 실행 시 초기화)
root = None
url_entry = None
path_var = None
quality_var = None
download_btn = None
stop_btn = None
log_area = None


def resource_path(relative_path):
    """PyInstaller 단일 exe 환경(_MEIPASS)과 일반 파이썬 실행 환경 모두에서 리소스 경로 반환."""
    try:
        base_path = sys._MEIPASS  # type: ignore[attr-defined]
    except Exception:
        base_path = os.path.abspath(".")
    return os.path.join(base_path, relative_path)


def _add_to_path(folder):
    if not folder:
        return
    current = os.environ.get("PATH", "")
    parts = [p.lower() for p in current.split(os.pathsep) if p]
    if folder.lower() not in parts:
        os.environ["PATH"] = folder + os.pathsep + current


def init_js_runtimes():
    """Deno / Node.js 실행 파일을 찾아 yt-dlp용 js_runtimes 설정 딕셔너리와 안내 문구를 반환."""
    js_runtimes = {}
    found_msgs = []

    # 1) Deno 탐색
    deno_candidates = [
        shutil.which("deno"),
        os.path.join(os.path.expanduser("~"), ".deno", "bin", "deno.exe"),
    ]
    deno_exe = next((p for p in deno_candidates if p and os.path.isfile(p)), None)
    if deno_exe:
        deno_dir = os.path.dirname(deno_exe)
        _add_to_path(deno_dir)
        js_runtimes["deno"] = {"path": deno_exe}
        found_msgs.append(f"✅ Deno 연결 성공: {deno_dir} (JS 런타임 활성화)")

    # 2) Node.js 탐색
    node_candidates = [
        shutil.which("node"),
        r"C:\Program Files\nodejs\node.exe",
        r"C:\Program Files (x86)\nodejs\node.exe",
        os.path.join(os.path.expanduser("~"), "AppData", "Roaming", "npm", "node.exe"),
    ]
    node_exe = next((p for p in node_candidates if p and os.path.isfile(p)), None)
    if node_exe:
        node_dir = os.path.dirname(node_exe)
        _add_to_path(node_dir)
        js_runtimes["node"] = {"path": node_exe}
        found_msgs.append(f"✅ Node.js 연결 성공: {node_dir} (JS 런타임 활성화)")

    if found_msgs:
        return js_runtimes, "\n".join(found_msgs)

    return {}, "⚠️ Node.js / Deno를 찾을 수 없습니다. (설치 권장)"


def resolve_ffmpeg_dir():
    """번들된 ffmpeg.exe 폴더를 우선 반환하고, 없으면 시스템 PATH의 ffmpeg 폴더 반환."""
    bundled = resource_path("ffmpeg.exe")
    if os.path.isfile(bundled):
        return os.path.dirname(bundled)
    system_ffmpeg = shutil.which("ffmpeg")
    if system_ffmpeg:
        return os.path.dirname(system_ffmpeg)
    return None


def resolve_ffmpeg_exe(ffmpeg_dir=None):
    """ffmpeg.exe 전체 경로 반환."""
    if ffmpeg_dir:
        candidate = os.path.join(ffmpeg_dir, "ffmpeg.exe")
        if os.path.isfile(candidate):
            return candidate
    bundled = resource_path("ffmpeg.exe")
    if os.path.isfile(bundled):
        return bundled
    return shutil.which("ffmpeg")


def resolve_ffprobe_exe(ffmpeg_dir=None):
    """ffprobe.exe 전체 경로 반환."""
    if ffmpeg_dir:
        candidate = os.path.join(ffmpeg_dir, "ffprobe.exe")
        if os.path.isfile(candidate):
            return candidate
    bundled = resource_path("ffprobe.exe")
    if os.path.isfile(bundled):
        return bundled
    return shutil.which("ffprobe")


def _run_hidden(cmd):
    """Windows에서 검은 콘솔 창이 깜빡이지 않도록 subprocess.run 실행."""
    creationflags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=creationflags,
    )


def probe_codecs(filepath, ffprobe_exe):
    """ffprobe로 영상 코덱, 픽셀 포맷, 오디오 코덱을 확인해 (v_codec, pix_fmt, a_codec) 반환."""
    if not ffprobe_exe or not os.path.isfile(filepath):
        return None, None, None
    cmd = [
        ffprobe_exe,
        "-v",
        "error",
        "-show_entries",
        "stream=codec_type,codec_name,pix_fmt",
        "-of",
        "json",
        filepath,
    ]
    res = _run_hidden(cmd)
    if res.returncode != 0:
        return None, None, None
    try:
        data = json.loads(res.stdout or "{}")
    except json.JSONDecodeError:
        return None, None, None

    v_codec = None
    pix_fmt = None
    a_codec = None
    for stream in data.get("streams") or []:
        stype = stream.get("codec_type")
        if stype == "video" and v_codec is None:
            v_codec = (stream.get("codec_name") or "").lower()
            pix_fmt = (stream.get("pix_fmt") or "").lower()
        elif stype == "audio" and a_codec is None:
            a_codec = (stream.get("codec_name") or "").lower()
    return v_codec, pix_fmt, a_codec


class LegacyPptPostProcessor(yt_dlp.postprocessor.PostProcessor):
    """구형 노트북 파워포인트에서 코덱 오류 없이 재생되도록 H.264 + AAC + faststart MP4 보장."""

    def __init__(self, downloader=None, ffmpeg_dir=None, logger=None):
        super().__init__(downloader)
        self._ffmpeg_dir = ffmpeg_dir
        self._logger = logger

    def _log(self, msg):
        if self._logger is not None:
            self._logger.info(msg)
        else:
            update_log(msg)

    def run(self, information):
        filepath = information.get("filepath")
        if not filepath or not os.path.isfile(filepath):
            return [], information

        if is_cancelled:
            raise yt_dlp.utils.DownloadError("사용자에 의해 작업이 취소되었습니다.")

        ffmpeg_exe = resolve_ffmpeg_exe(self._ffmpeg_dir)
        ffprobe_exe = resolve_ffprobe_exe(self._ffmpeg_dir)
        if not ffmpeg_exe:
            raise yt_dlp.utils.DownloadError(
                "ffmpeg.exe를 찾을 수 없어 구형 PPT용 MP4 변환을 진행할 수 없습니다."
            )

        v_codec, pix_fmt, a_codec = probe_codecs(filepath, ffprobe_exe)
        video_ok = v_codec == "h264" and pix_fmt == "yuv420p"
        audio_ok = a_codec in ("aac", None)

        stem, _ext = os.path.splitext(filepath)
        tmp_out = f"{stem}.__ppt_tmp__.mp4"
        target_path = f"{stem}.mp4"

        if video_ok and audio_ok:
            self._log("✅ 구형 PPT 호환 코덱(H.264 + AAC) 확인 — 빠른 최적화(faststart) 적용 중...")
            cmd = [
                ffmpeg_exe,
                "-y",
                "-i",
                filepath,
                "-c",
                "copy",
                "-movflags",
                "+faststart",
                tmp_out,
            ]
        else:
            self._log(
                f"🔄 구형 PPT 호환 형식(H.264 + AAC)으로 변환 중... (현재: {v_codec or '?'}/{pix_fmt or '?'}, 오디오: {a_codec or '없음'})"
            )
            cmd = [
                ffmpeg_exe,
                "-y",
                "-i",
                filepath,
                "-c:v",
                "libx264",
                "-profile:v",
                "high",
                "-level",
                "4.1",
                "-pix_fmt",
                "yuv420p",
                "-preset",
                "fast",
                "-crf",
                "20",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-movflags",
                "+faststart",
                tmp_out,
            ]

        res = _run_hidden(cmd)

        if is_cancelled:
            if os.path.exists(tmp_out):
                os.remove(tmp_out)
            raise yt_dlp.utils.DownloadError("사용자에 의해 작업이 취소되었습니다.")

        if res.returncode != 0 or not os.path.isfile(tmp_out) or os.path.getsize(tmp_out) == 0:
            if os.path.exists(tmp_out):
                os.remove(tmp_out)
            err_tail = (res.stderr or "").strip()[-300:]
            raise yt_dlp.utils.DownloadError(
                f"구형 PPT용 MP4 변환 중 오류가 발생했습니다.\n{err_tail}"
            )

        os.replace(tmp_out, target_path)
        if os.path.abspath(filepath) != os.path.abspath(target_path) and os.path.exists(filepath):
            os.remove(filepath)
        information["filepath"] = target_path
        self._log("📊 구형 PPT 호환 MP4 준비 완료! (H.264 / yuv420p / AAC)")
        return [], information


class MyLogger:
    def __init__(self, log_callback=None):
        self._log = log_callback if log_callback is not None else update_log
        self.warnings = []
        self.errors = []

    def debug(self, msg):
        pass

    def info(self, msg):
        self._log(msg)

    def warning(self, msg):
        text = str(msg)
        self.warnings.append(text)
        self._log(f"[경고] {text}")

    def error(self, msg):
        text = str(msg)
        self.errors.append(text)
        self._log(f"[에러] {text}")


def update_log(message):
    if root is not None:
        root.after(0, lambda m=message: _write_log(m))


def _write_log(message):
    if log_area is None:
        return
    log_area.config(state=tk.NORMAL)
    log_area.insert(tk.END, f"{message}\n")
    log_area.see(tk.END)
    log_area.config(state=tk.DISABLED)


def check_cancel_hook(d):
    if is_cancelled:
        raise yt_dlp.utils.DownloadError("사용자에 의해 작업이 취소되었습니다.")


def _is_partial_or_unmerged(filepath):
    """다운로드 실패·취소로 남은 임시/미병합 스트림 파일(.f398.mp4, .part, .ytdl 등)인지 판별."""
    name = os.path.basename(filepath).lower()
    if name.endswith((".part", ".ytdl", ".__ppt_tmp__.mp4")):
        return True
    if re.search(r"\.f\d+\.[^.]+$", name):
        return True
    return False


def _cleanup_partial_files(tracked_files):
    """추적된 파일 중 미병합/임시 파일(.fXXX.mp4, .part, .ytdl 등)만 안전하게 삭제."""
    candidates = set()
    for fp in tracked_files:
        if not fp:
            continue
        candidates.add(fp)
        candidates.add(fp + ".part")
        candidates.add(fp + ".ytdl")
        stem, _ext = os.path.splitext(fp)
        candidates.add(f"{stem}.__ppt_tmp__.mp4")

    removed = []
    for path in candidates:
        if _is_partial_or_unmerged(path) and os.path.isfile(path):
            try:
                os.remove(path)
                removed.append(path)
            except OSError:
                pass
    return removed


def _should_retry_with_default(error_text):
    text = str(error_text or "")
    return (
        "HTTP Error 403" in text
        or "403: Forbidden" in text
        or "Requested format is not available" in text
    )


def build_ydl_opts(
    save_path,
    mode,
    logger,
    progress_hooks,
    js_runtimes=None,
    url="",
    player_clients=("visionos",),
):
    """모드별 yt-dlp 옵션 딕셔너리와 성공 시 안내 메시지를 생성."""
    ffmpeg_dir = resolve_ffmpeg_dir()
    is_playlist = "/playlist" in (url or "").lower()

    if mode == 3:
        out_tmpl = os.path.join(save_path, "%(title)s.%(ext)s")
    elif mode == 4:
        out_tmpl = os.path.join(save_path, "%(title)s_구형PPT용.%(ext)s")
    else:
        out_tmpl = os.path.join(save_path, "%(title)s (%(height)sp).%(ext)s")

    ydl_opts = {
        "outtmpl": out_tmpl,
        "noplaylist": not is_playlist,
        "extract_flat": False,
        "logger": logger,
        "progress_hooks": progress_hooks,
        "merge_output_format": "mp4",
        "nocheckcertificate": True,
        "ignoreerrors": is_playlist,
        "remote_components": ["ejs:github"],
    }

    if player_clients:
        ydl_opts["extractor_args"] = {
            "youtube": {"player_client": list(player_clients)}
        }

    if ffmpeg_dir:
        ydl_opts["ffmpeg_location"] = ffmpeg_dir

    if js_runtimes:
        ydl_opts["js_runtimes"] = js_runtimes

    if mode == 3:
        ydl_opts.update(
            {
                "format": "bestaudio/best",
                "postprocessors": [
                    {
                        "key": "FFmpegExtractAudio",
                        "preferredcodec": "mp3",
                        "preferredquality": "192",
                    }
                ],
            }
        )
        final_msg = "🎵 MP3 변환 완료!"
    elif mode == 4:
        ydl_opts.update(
            {
                "format": (
                    "bestvideo[height<=1080][vcodec^=avc1]+bestaudio[acodec^=mp4a]/"
                    "bestvideo[height<=1080]+bestaudio/"
                    "best[height<=1080]/best"
                ),
            }
        )
        final_msg = "📊 구형 PPT용 호환 MP4 다운로드 완료!"
    elif mode == 1:
        ydl_opts.update(
            {
                "format": "bestvideo[height<=1080]+bestaudio/best[height<=1080]/best",
            }
        )
        final_msg = "✨ 1080p 영상 다운로드 완료!"
    else:
        ydl_opts.update(
            {
                "format": "bestvideo[height<=720]+bestaudio/best[height<=720]/best",
            }
        )
        final_msg = "👍 720p 영상 다운로드 완료!"

    return ydl_opts, final_msg


def start_download_thread():
    global is_cancelled
    is_cancelled = False

    url = url_entry.get().strip()
    save_path = path_var.get().strip()

    if not url:
        messagebox.showwarning("경고", "유튜브 주소를 입력해주세요.")
        return

    if not os.path.exists(save_path):
        messagebox.showwarning("경고", "저장 폴더가 존재하지 않습니다.")
        return

    mode = quality_var.get()
    if mode == 3:
        mode_text = "MP3 오디오 추출"
    elif mode == 4:
        mode_text = "구형 PPT용 호환 MP4 다운로드"
    else:
        mode_text = "영상 다운로드"

    download_btn.config(state=tk.DISABLED, bg="#E0E0E0")
    stop_btn.config(state=tk.NORMAL, bg="#FF6B6B")

    log_area.config(state=tk.NORMAL)
    log_area.delete(1.0, tk.END)
    js_runtimes, js_msg = init_js_runtimes()
    log_area.insert(tk.END, f"{js_msg}\n")
    log_area.insert(tk.END, f"🚀 [{mode_text}] 시작합니다!\n")
    log_area.see(tk.END)
    log_area.config(state=tk.DISABLED)

    threading.Thread(
        target=run_download,
        args=(url, save_path, mode, js_runtimes),
        daemon=True,
    ).start()


def stop_download():
    global is_cancelled
    is_cancelled = True
    update_log("\n⛔ 작업 중지 요청됨... 잠시만 기다려주세요.")
    stop_btn.config(state=tk.DISABLED, bg="#E0E0E0")


def run_download(url, save_path, mode, js_runtimes=None):
    # 기본은 visionos(tv_samsung 403/소리 누락 오류 회피), 실패 시 기본 클라이언트(None)로 1회 자동 재시도
    client_attempts = [("visionos",), None]
    last_error_msg = None

    for attempt_idx, player_clients in enumerate(client_attempts):
        logger = MyLogger()
        progress_state = {"finished_count": 0}
        tracked_files = set()

        def track_progress_hook(d):
            check_cancel_hook(d)
            for key in ("filename", "tmpfilename"):
                fp = d.get(key)
                if fp:
                    tracked_files.add(fp)
            if d.get("status") == "finished":
                progress_state["finished_count"] += 1

        ydl_opts, final_msg = build_ydl_opts(
            save_path=save_path,
            mode=mode,
            logger=logger,
            progress_hooks=[track_progress_hook],
            js_runtimes=js_runtimes,
            url=url,
            player_clients=player_clients,
        )

        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                if mode == 4:
                    ydl.add_post_processor(
                        LegacyPptPostProcessor(
                            ffmpeg_dir=ydl_opts.get("ffmpeg_location"),
                            logger=logger,
                        ),
                        when="post_process",
                    )
                ret_code = ydl.download([url])

            finished_count = progress_state["finished_count"]
            if is_cancelled:
                _cleanup_partial_files(tracked_files)
                root.after(0, lambda: finish_download(False, "작업이 중지되었습니다."))
                return

            if ret_code != 0 or (logger.errors and finished_count == 0):
                detail = (
                    logger.errors[-1]
                    if logger.errors
                    else f"다운로드 중 오류가 발생했습니다. (코드: {ret_code})"
                )
                last_error_msg = detail
                _cleanup_partial_files(tracked_files)
                has_next = attempt_idx + 1 < len(client_attempts)
                if has_next and (_should_retry_with_default(detail) or finished_count == 0):
                    update_log("🔄 다른 유튜브 연결 방식으로 자동 재시도합니다...")
                    continue
                root.after(0, lambda d=detail: finish_download(False, d))
                return

            if finished_count == 0:
                _cleanup_partial_files(tracked_files)
                root.after(
                    0,
                    lambda: finish_download(
                        False, "다운로드된 파일이 없습니다. 링크나 네트워크 상태를 확인해주세요."
                    ),
                )
                return

            if logger.errors:
                partial_msg = f"{final_msg} (일부 항목 {len(logger.errors)}건 실패)"
                root.after(0, lambda m=partial_msg: finish_download(True, m))
            else:
                root.after(0, lambda m=final_msg: finish_download(True, m))
            return

        except Exception as e:
            error_msg = str(e)
            last_error_msg = error_msg
            _cleanup_partial_files(tracked_files)
            if is_cancelled or "사용자에 의해" in error_msg:
                root.after(
                    0,
                    lambda: finish_download(False, "⛔ 사용자가 작업을 중지했습니다."),
                )
                return

            has_next = attempt_idx + 1 < len(client_attempts)
            if has_next and _should_retry_with_default(error_msg):
                update_log("🔄 다른 유튜브 연결 방식으로 자동 재시도합니다...")
                continue

            root.after(0, lambda m=error_msg: finish_download(False, m))
            return

    if last_error_msg:
        root.after(0, lambda m=last_error_msg: finish_download(False, m))


def finish_download(success, message):
    download_btn.config(
        state=tk.NORMAL,
        text="다운로드 시작 (Click)",
        bg=COLORS["btn_primary"],
    )
    stop_btn.config(state=tk.DISABLED, bg="#E0E0E0")

    if success:
        update_log(f"\n🎉 {message}")
        messagebox.showinfo("성공", message)
    else:
        if "중지" in message or "취소" in message:
            update_log(f"\n{message}")
            messagebox.showinfo("중지", message)
        else:
            short_msg = message[:200] + "..." if len(message) > 200 else message
            update_log(f"\n💦 상세 내용: {message}")
            messagebox.showerror("실패/중단", f"상태:\n{short_msg}")


def select_folder():
    folder = filedialog.askdirectory()
    if folder:
        path_var.set(folder)


def main():
    global root, url_entry, path_var, quality_var, download_btn, stop_btn, log_area

    root = tk.Tk()
    root.title(f"나만의 유튜브 다운로더 ✨ (Record Tuner) v{APP_VERSION}")
    root.geometry("620x680")
    root.resizable(False, False)
    root.configure(bg=COLORS["bg"])

    if getattr(sys, "frozen", False):
        default_path = os.path.dirname(sys.executable)
    else:
        default_path = os.path.dirname(os.path.abspath(__file__))

    path_var = StringVar(value=default_path)
    quality_var = tk.IntVar(value=2)

    frame_top = tk.Frame(root, bg=COLORS["bg"])
    frame_top.pack(pady=(15, 5))

    tk.Label(
        frame_top,
        text="YouTube 링크를 넣어주세요 👇",
        font=FONT_TITLE,
        bg=COLORS["bg"],
        fg=COLORS["text"],
    ).pack(pady=(0, 5))

    url_entry = tk.Entry(
        frame_top,
        width=55,
        font=("Arial", 11),
        bg=COLORS["input_bg"],
        relief="flat",
        highlightthickness=1,
        highlightbackground="#DDDDDD",
    )
    url_entry.pack(ipady=5)

    frame_folder = tk.Frame(root, bg=COLORS["bg"])
    frame_folder.pack(pady=(5, 10))

    tk.Label(
        frame_folder,
        text="저장 위치:",
        font=FONT_MAIN,
        bg=COLORS["bg"],
        fg=COLORS["text"],
    ).pack(side=tk.LEFT)

    path_entry = tk.Entry(
        frame_folder,
        textvariable=path_var,
        width=40,
        state="readonly",
        font=FONT_MAIN,
        bg="#F0F0F0",
        relief="flat",
    )
    path_entry.pack(side=tk.LEFT, padx=5, ipady=3)

    btn_folder = tk.Button(
        frame_folder,
        text="📂 폴더 변경",
        command=select_folder,
        bg=COLORS["btn_secondary"],
        fg="#444444",
        font=FONT_MAIN,
        relief="flat",
        activebackground="#A0E7E5",
    )
    btn_folder.pack(side=tk.LEFT)

    frame_opts = tk.Frame(root, bg=COLORS["bg"], pady=5)
    frame_opts.pack()

    tk.Label(
        frame_opts,
        text="어떤 형태로 받을까요?",
        font=FONT_BOLD,
        bg=COLORS["bg"],
        fg=COLORS["text"],
    ).pack(anchor="w", padx=20, pady=(0, 5))

    radio_style = {
        "bg": COLORS["bg"],
        "fg": COLORS["text"],
        "font": FONT_MAIN,
        "activebackground": COLORS["bg"],
    }

    frame_radios = tk.Frame(frame_opts, bg=COLORS["bg"])
    frame_radios.pack()

    r1 = Radiobutton(
        frame_radios,
        text="✨ 1080p (FHD)",
        variable=quality_var,
        value=1,
        **radio_style,
    )
    r1.grid(row=0, column=0, sticky="w", padx=18, pady=2)

    r2 = Radiobutton(
        frame_radios,
        text="📺 720p (기본)",
        variable=quality_var,
        value=2,
        **radio_style,
    )
    r2.grid(row=0, column=1, sticky="w", padx=18, pady=2)

    r4 = Radiobutton(
        frame_radios,
        text="📊 구형 PPT용 (호환 MP4)",
        variable=quality_var,
        value=4,
        **radio_style,
    )
    r4.grid(row=1, column=0, sticky="w", padx=18, pady=2)

    r3 = Radiobutton(
        frame_radios,
        text="🎵 MP3 오디오",
        variable=quality_var,
        value=3,
        **radio_style,
    )
    r3.grid(row=1, column=1, sticky="w", padx=18, pady=2)

    tk.Label(
        frame_opts,
        text="💡 구형 PPT용: 구형 노트북 파워포인트에서도 끊김 없이 재생되는 H.264 + AAC MP4로 저장합니다.",
        font=("맑은 고딕", 8),
        bg=COLORS["bg"],
        fg="#888888",
    ).pack(pady=(5, 0))

    frame_btns = tk.Frame(root, bg=COLORS["bg"], pady=10)
    frame_btns.pack()

    download_btn = tk.Button(
        frame_btns,
        text="다운로드 시작 (Click)",
        command=start_download_thread,
        bg=COLORS["btn_primary"],
        fg="white",
        font=("맑은 고딕", 14, "bold"),
        relief="flat",
        width=20,
        height=1,
        activebackground=COLORS["highlight"],
        cursor="hand2",
    )
    download_btn.pack(side=tk.LEFT, padx=5)

    stop_btn = tk.Button(
        frame_btns,
        text="🛑 작업 중지",
        command=stop_download,
        bg="#E0E0E0",
        fg="white",
        font=FONT_BOLD,
        relief="flat",
        width=10,
        height=2,
        state=tk.DISABLED,
        cursor="hand2",
    )
    stop_btn.pack(side=tk.LEFT, padx=5)

    frame_log = tk.Frame(root, bg=COLORS["bg"])
    frame_log.pack(fill=tk.BOTH, expand=True, padx=20, pady=(5, 5))

    tk.Label(
        frame_log,
        text="진행 상황:",
        font=("맑은 고딕", 9),
        bg=COLORS["bg"],
        fg="#888888",
    ).pack(anchor="w")

    log_area = scrolledtext.ScrolledText(
        frame_log,
        height=12,
        state=tk.DISABLED,
        font=("Consolas", 9),
        bg="#FAF8F0",
        relief="flat",
        padx=10,
        pady=10,
    )
    log_area.pack(fill=tk.BOTH, expand=True)

    frame_footer = tk.Frame(root, bg=COLORS["bg"])
    frame_footer.pack(side=tk.BOTTOM, fill=tk.X, padx=20, pady=(0, 12))

    footer_left = tk.Frame(frame_footer, bg=COLORS["bg"])
    footer_left.pack(side=tk.LEFT)

    tk.Label(
        footer_left,
        text=f"v{APP_VERSION}",
        font=("맑은 고딕", 9),
        bg=COLORS["bg"],
        fg="#AAAAAA",
    ).pack(side=tk.LEFT, padx=(0, 8))

    tk.Button(
        footer_left,
        text="🔄 업데이트 확인",
        command=lambda: check_for_updates_async(root, GITHUB_REPO, APP_VERSION, manual=True),
        bg="#EFEAE1",
        fg="#666666",
        font=("맑은 고딕", 8),
        relief="flat",
        activebackground="#E2DBD0",
        cursor="hand2",
        padx=8,
        pady=2,
    ).pack(side=tk.LEFT)

    creator_label = tk.Label(
        frame_footer,
        text="만든이 : 기록조율사",
        font=("맑은 고딕", 9),
        bg=COLORS["bg"],
        fg="#AAAAAA",
    )
    creator_label.pack(side=tk.RIGHT)

    # 프로그램 실행 1.2초 후 백그라운드에서 새 버전 여부 자동 확인 (화면 멈춤 없음)
    root.after(
        1200,
        lambda: check_for_updates_async(root, GITHUB_REPO, APP_VERSION, manual=False),
    )

    root.mainloop()


if __name__ == "__main__":
    main()
