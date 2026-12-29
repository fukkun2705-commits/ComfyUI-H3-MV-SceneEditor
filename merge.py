"""CPU/SSD-only assembly of existing Part videos; no generation nodes."""
import os
import re
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

from . import project as p
from . import parts as mp

VIDEO_EXT = {".mp4", ".mov", ".mkv", ".webm"}
_MERGE_LOCK = threading.Lock()


def ffmpeg_executable():
    # ComfyUI installations often already have either ffmpeg on PATH or
    # imageio-ffmpeg (e.g. VideoHelperSuite dependency). No download/install.
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg
        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and (Path(exe).is_file() or shutil.which(exe)):
            return exe
    except (ImportError, RuntimeError, OSError):
        pass
    raise ValueError("FFmpegが見つかりません。既存のFFmpegをPATHに追加するか、ComfyUI環境のimageio-ffmpegを確認してください。")


def run_ffmpeg(exe, args, stage):
    try:
        proc = subprocess.run(
            [exe, "-hide_banner", "-nostdin", *map(str, args)],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except OSError as exc:
        raise ValueError(f"{stage}: FFmpegを実行できません: {exc}") from exc
    if proc.returncode:
        tail = "\n".join(proc.stderr.strip().splitlines()[-8:])
        raise ValueError(f"{stage}: FFmpeg処理に失敗しました。\n{tail}")
    return proc


def output_folder(name):
    import folder_paths
    p.project_path(name)
    root = Path(folder_paths.get_output_directory()).resolve()
    relative = Path("video") / "MiniMax_H3_MusicVideo" / name
    folder = root / relative
    # Refuse redirects outside the actual output folder (including symlinks).
    if folder.resolve() != folder or not folder.resolve().is_relative_to(root):
        raise ValueError("プロジェクト出力先のパスが不正です。")
    return folder, relative


def read_plan(name, revision):
    path = p.project_path(name)
    doc, actual = mp.read_document(p.relative(path))
    if revision != actual:
        raise p.ConflictError("保存済みプロジェクトが変更されています。読み込み直してください。")
    if len(doc["parts"]) < 2:
        raise ValueError("全Part結合には2 Part以上が必要です。")
    wave, sr = p.decode_audio(p.safe_path(doc["audio"], p.AUDIO_EXT))
    plans = mp.plan_parts(doc, int(wave.shape[-1]), sr)
    return doc, wave, sr, plans


def file_matches(name, index):
    return (isinstance(name, str) and len(name) <= 255
            and re.fullmatch(rf"Part_{index:03d}_[^/\\\x00-\x1f]+", name, flags=re.IGNORECASE)
            and Path(name).suffix.lower() in VIDEO_EXT)


def safe_video(folder, name, index):
    if not file_matches(name, index):
        raise ValueError(f"Part {index}: 対応するPart動画を選んでください。")
    path = folder / name
    if path.resolve() != path or not path.is_file():
        raise ValueError(f"Part {index}: 動画ファイルが見つかりません。")
    if path.stat().st_size <= 0:
        raise ValueError(f"Part {index}: 動画ファイルが空です。")
    return path


def uses_part_mix(part):
    return any(c["scene_type"] == "story_audio" for c in part["clips"])


def list_files(name, revision):
    doc, wave, sr, plans = read_plan(name, revision)
    del wave
    folder, relative = output_folder(name)
    files = list(folder.iterdir()) if folder.is_dir() else []
    result = []
    for i, plan in enumerate(plans, 1):
        matches = []
        for f in files:
            if not file_matches(f.name, i):
                continue
            try:
                path = safe_video(folder, f.name, i)
                st = path.stat()
                matches.append({"name": f.name, "bytes": st.st_size, "mtime": st.st_mtime})
            except (ValueError, OSError):
                continue
        matches.sort(key=lambda f: (f["mtime"], f["name"]), reverse=True)
        result.append({"index": i, "start": plan["start_sample"]/sr, "end": plan["end_sample"]/sr,
                       "frames": plan["output_frames"], "files": matches,
                       "audio_source": "part_mix" if uses_part_mix(doc["parts"][i-1]) else "master"})
    return {"parts": result, "folder": relative.as_posix(), "revision": revision,
            "sample_rate": sr, "audio_seconds": (plans[-1]["end_sample"]-plans[0]["start_sample"])/sr,
            "video_frames": sum(x["output_frames"] for x in plans)}


def probe_video(exe, path, expected_frames):
    # The ffmpeg executable alone is sufficient, including the bundled imageio
    # build on Windows where ffprobe may not be shipped. Copy packets to null:
    # no GPU, no frame buffers, no decoding of the selected videos.
    proc = run_ffmpeg(exe, ["-nostats", "-i", path, "-map", "0:v:0", "-c:v", "copy",
                            "-an", "-sn", "-dn", "-f", "null", "-", "-progress", "pipe:1"],
                      path.name)
    header = proc.stderr.split("Stream mapping:", 1)[0]
    match = re.search(r"^\s*Stream #0:\d+[^\r\n]*?Video:\s*(.+)$", header, re.MULTILINE)
    if not match:
        raise ValueError(f"{path.name}: 映像ストリームを確認できません。")
    line = match.group(1)
    codec = re.match(r"([a-zA-Z0-9_]+)", line)
    # Pixel format may contain a color description such as (tv, bt709).
    dims = re.search(r",\s*([a-zA-Z0-9_]+)(?:\([^)]*\))?,\s*(\d{2,5})x(\d{2,5})\b", line)
    fps = re.search(r"(?:^|,\s*)(\d+(?:\.\d+)?)\s+fps\b", line)
    counts = re.findall(r"^frame=\s*(\d+)\s*$", proc.stdout, re.MULTILINE)
    if not (codec and dims and fps and counts):
        raise ValueError(f"{path.name}: 解像度・fps・フレーム数を確認できません。")
    codec = codec.group(1).lower()
    if codec not in {"h264", "hevc", "av1", "mpeg4"}:
        raise ValueError(f"{path.name}: MP4への無劣化結合に対応していない映像コーデックです ({codec})。")
    if abs(float(fps.group(1)) - p.FPS) > 0.001:
        raise ValueError(f"{path.name}: 映像が24fpsではありません。")
    frames = int(counts[-1])
    if frames != expected_frames:
        raise ValueError(f"{path.name}: 予定 {expected_frames}f に対して実際 {frames}f です。正しい動画を選んでください。")
    sar = re.search(r"\bSAR (\d+):(\d+)\b", line)
    # Match codec, pixel format, size and sample-aspect-ratio. Different bitrate
    # is fine. Video parameters remain native (no re-encoding or scaling).
    signature = (codec, dims.group(1), int(dims.group(2)), int(dims.group(3)),
                 (int(sar.group(1)), int(sar.group(2))) if sar else (1, 1))
    return signature


def fingerprint(file):
    st = file.stat()
    return st.st_size, st.st_mtime_ns


def append_master_raw(stream, wave, start, end):
    import numpy as np
    for a in range(start, end, 262144):
        b = min(end, a + 262144)
        chunk = wave[..., a:b].detach().cpu().numpy()
        stream.write(np.ascontiguousarray(chunk.T, dtype="<f4").tobytes())


def write_master_raw(path, wave, start, end):
    with path.open("wb") as stream:
        append_master_raw(stream, wave, start, end)
    channels = int(wave.shape[0])
    if path.stat().st_size != (end-start)*channels*4:
        raise ValueError("元楽曲の選択範囲を正確に書き出せませんでした。")
    return channels


def write_mixed_raw(exe, path, wave, sr, plans, sources, mixed_parts):
    """Assemble exact sample ranges. Never apply story gains a second time."""
    channels = int(wave.shape[0])
    frame_bytes = channels*4
    decoded = path.parent / "part_audio.f32"
    with path.open("wb") as stream:
        for i, (plan, source) in enumerate(zip(plans, sources), 1):
            a, b = plan["start_sample"], plan["end_sample"]
            samples = b-a
            if i not in mixed_parts:
                append_master_raw(stream, wave, a, b)
                print(f"[H3 MV Merge Audio] Part {i}: MASTER; samples={samples}", flush=True)
                continue
            # Decode the completed Part mix to the original song's sample
            # format and timeline origin. Limit excess decoding for bad inputs.
            run_ffmpeg(exe, ["-v", "error", "-i", source, "-map", "0:a:0",
                            "-vn", "-sn", "-dn", "-af", f"aresample={sr}:first_pts=0",
                            "-ar", sr, "-ac", channels, "-t", f"{samples/sr+.25:.9f}",
                            "-c:a", "pcm_f32le", "-f", "f32le", "-n", decoded],
                       f"Part {i} の完成音声取得")
            size = decoded.stat().st_size
            actual, remainder = divmod(size, frame_bytes)
            # AAC or container padding can add a small trailing duration.
            # Only accept small differences; reject absent or wrong-length audio.
            if remainder or actual <= 0 or actual < samples-round(sr*.002) or actual > samples+round(sr*.1):
                raise ValueError(f"Part {i}: 完成音声の尺が不正です（予定 {samples/sr:.6f}秒 / 実際 {actual/sr:.6f}秒）。対応するPart動画を選んでください。")
            with decoded.open("rb") as source_stream:
                remaining = min(actual, samples)*frame_bytes
                while remaining:
                    chunk = source_stream.read(min(remaining, 1048576))
                    if not chunk:
                        raise ValueError(f"Part {i}: 完成音声を読み込めませんでした。")
                    stream.write(chunk)
                    remaining -= len(chunk)
            if actual < samples:
                append_master_raw(stream, wave, a+actual, b)
            decoded.unlink()
            print(f"[H3 MV Merge Audio] Part {i}: PART_MIX; samples={samples}; decoded={actual}; trim={max(0,actual-samples)}; master_tail={max(0,samples-actual)}", flush=True)
    if path.stat().st_size != sum(plan["end_sample"]-plan["start_sample"] for plan in plans)*frame_bytes:
        raise ValueError("結合音声のサンプル数が一致しません。")
    return channels


def commit_result(temp, folder):
    # Reserve only a NEW filename; never overwrite an existing video.
    for i in range(1, 100000):
        final = folder / f"MV_Merged_{i:05d}_.mp4"
        try:
            fd = os.open(final, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        except FileExistsError:
            continue
        os.close(fd)
        try:
            os.replace(temp, final)
        except BaseException:
            final.unlink(missing_ok=True)
            raise
        return final
    raise ValueError("新しい出力ファイル名を確保できません。")


def merge_parts(name, revision, selections):
    if not _MERGE_LOCK.acquire(blocking=False):
        raise p.ConflictError("別のMV結合処理が実行中です。完了後に再実行してください。")
    try:
        return _merge_parts(name, revision, selections)
    finally:
        _MERGE_LOCK.release()


def _merge_parts(name, revision, selections):
    exe = ffmpeg_executable()
    doc, wave, sr, plans = read_plan(name, revision)
    folder, relative = output_folder(name)
    if not isinstance(selections, list) or len(selections) != len(plans):
        raise ValueError("すべてのPartについて動画を1本ずつ選択してください。")
    paths = [safe_video(folder, item, i) for i, item in enumerate(selections, 1)]
    stats = [fingerprint(path) for path in paths]
    mixed_parts = [i for i, part in enumerate(doc["parts"], 1) if uses_part_mix(part)]
    total_frames = sum(plan["output_frames"] for plan in plans)
    start, end = plans[0]["start_sample"], plans[-1]["end_sample"]
    print(f"[H3 MV Merge] START project={name}; parts={len(paths)}; frames={total_frames}; master={start/sr:.6f}-{end/sr:.6f}s", flush=True)

    expected = None
    # Validate ALL inputs before creating the temporary assembly.
    for i, (path, plan) in enumerate(zip(paths, plans), 1):
        signature = probe_video(exe, path, plan["output_frames"])
        if expected is None:
            expected = signature
        elif signature != expected:
            raise ValueError(f"Part {i}: コーデック・ピクセル形式・解像度が他Partと一致しません。同じ生成設定で作成してください。")
        print(f"[H3 MV Merge] Part {i}: {path.name}; {plan['output_frames']}f; {signature[2]}x{signature[3]}; {signature[0]}", flush=True)

    # All temporary files are on the output disk. The source files stay intact.
    # Use normalized video-only MP4s, so the concat demuxer cannot use padded
    # AAC duration to place subsequent video segments.
    raw_bytes = (end-start)*int(wave.shape[0])*4
    if shutil.disk_usage(folder).free < 2*sum(s[0] for s in stats)+raw_bytes*(2 if mixed_parts else 1)+64*1024*1024:
        raise ValueError("出力ディスクの空き容量が不足しています。")
    with tempfile.TemporaryDirectory(prefix=".h3_merge_", dir=folder) as tempdir:
        tmp = Path(tempdir)
        concat = []
        for i, (path, plan) in enumerate(zip(paths, plans), 1):
            dest = tmp / f"part_{i:03d}.mp4"
            run_ffmpeg(exe, ["-v", "error", "-i", path, "-map", "0:v:0", "-c:v", "copy",
                              "-an", "-sn", "-dn", "-map_metadata", "-1",
                              "-video_track_timescale", "24000", "-n", dest],
                       f"Part {i} の音声分離")
            concat.append(f"file '{dest.name}'\nduration {plan['output_frames']/p.FPS:.12f}\n")
        if any(fingerprint(path) != stat for path, stat in zip(paths, stats)):
            raise ValueError("結合中に元Part動画が変更されました。生成完了後に再実行してください。")
        concat_file = tmp / "parts.ffconcat"
        concat_file.write_text("ffconcat version 1.0\n" + "".join(concat), encoding="ascii")
        raw_file = tmp / "master.f32"
        channels = (write_mixed_raw(exe, raw_file, wave, sr, plans, paths, mixed_parts)
                    if mixed_parts else write_master_raw(raw_file, wave, start, end))
        if any(fingerprint(path) != stat for path, stat in zip(paths, stats)):
            raise ValueError("結合中に元Part動画が変更されました。生成完了後に再実行してください。")
        del wave
        merged = tmp / "merged.mp4"
        run_ffmpeg(exe, ["-v", "error", "-f", "concat", "-safe", "1", "-i", concat_file,
                          "-f", "f32le", "-ar", sr, "-ac", channels, "-i", raw_file,
                          "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac",
                          "-b:a", "320k", "-video_track_timescale", "24000",
                          "-movflags", "+faststart", "-n", merged], "全Part結合")
        if probe_video(exe, merged, total_frames) != expected:
            raise ValueError("結合後の映像形式が元Partと一致しません。")
        final = commit_result(merged, folder)
    result = {"path": (relative / final.name).as_posix(), "frames": total_frames,
              "video_seconds": total_frames/p.FPS, "audio_seconds": (end-start)/sr,
              "audio_samples": end-start, "sample_rate": sr, "parts": len(paths),
              "width": expected[2], "height": expected[3], "codec": expected[0],
              "mixed_parts": mixed_parts}
    print(f"[H3 MV Merge] DONE {result['path']}; video={result['video_seconds']:.6f}s; audio_input={result['audio_seconds']:.6f}s; mixed_parts={mixed_parts}; audio_samples={end-start} @ {sr}Hz; video=stream copy; audio=AAC", flush=True)
    return result
