"""Independent multipart project storage and active-part loader."""
import hashlib
import json
import os
import tempfile
from . import project as p

MAX_PARTS = 64
MAX_DOCUMENT_BYTES = 2_000_000


def clean_document(raw):
    if not isinstance(raw, dict) or raw.get("generation_mode") != "REF2VA":
        raise ValueError("MVプロジェクト形式が不正です。")
    if raw.get("version") == 1:
        raw = {"version": 2, "generation_mode": "REF2VA", "audio": raw.get("audio"),
               "active_part": 1, "parts": [raw]}
    if raw.get("version") != 2:
        raise ValueError("未対応のMVプロジェクトバージョンです。")
    audio = raw.get("audio")
    if audio != "":
        audio = p.relative(p.safe_path(audio, p.AUDIO_EXT))
    parts = raw.get("parts")
    active = raw.get("active_part")
    if not isinstance(parts, list) or not 1 <= len(parts) <= MAX_PARTS:
        raise ValueError(f"Part数は1〜{MAX_PARTS}にしてください。")
    if type(active) is not int or not 1 <= active <= len(parts):
        raise ValueError("選択Partが不正です。")
    if audio == "" and (len(parts) != 1 or active != 1):
        raise ValueError("楽曲未設定の下書きは1 Partにしてください。")
    cleaned = []
    for i, part in enumerate(parts, 1):
        if not isinstance(part, dict):
            raise ValueError(f"Part {i}: 設定形式が不正です。")
        try:
            c = p.clean_project({**part, "version": 1, "generation_mode": "REF2VA", "audio": audio},
                                require_complete=False, allow_empty_audio=True)
            if audio == "" and (c["start_seconds"] != 0 or c["end_seconds"] is not None):
                raise ValueError("楽曲未設定の下書きは開始0秒・曲末までにしてください。")
            if len(parts) > 1 and not c["final_fit"]:
                raise ValueError("複数PartではFinal FitをONにしてください。")
            if i < len(parts) and c["end_seconds"] is None:
                raise ValueError("最終Part以外は終了秒を指定してください。")
            cleaned.append({k: c[k] for k in ("start_seconds", "end_seconds", "final_fit", "clips")})
        except (ValueError, FileNotFoundError) as exc:
            raise ValueError(f"Part {i}: {exc}") from exc
    return {"version": 2, "generation_mode": "REF2VA", "audio": audio,
            "active_part": active, "parts": cleaned}


def active_project(doc, require_complete=True):
    index = doc["active_part"]
    try:
        return p.clean_project({**doc["parts"][index - 1], "version": 1,
                                "generation_mode": "REF2VA", "audio": doc["audio"]},
                               require_complete=require_complete)
    except (ValueError, FileNotFoundError) as exc:
        raise ValueError(f"Part {index}: {exc}") from exc


def read_document(path):
    file = p.safe_path(path, {".json"})
    rel = p.relative(file)
    pieces = rel.split("/")
    if len(pieces) != 3 or pieces[0] != p.PROJECTS or pieces[2] != "mv_project.json" or file != p.project_path(pieces[1]):
        raise ValueError("MV専用エディターのプロジェクトを指定してください。")
    raw = file.read_bytes()
    if len(raw) > MAX_DOCUMENT_BYTES:
        raise ValueError("プロジェクトJSONが大きすぎます。")
    return clean_document(json.loads(raw.decode("utf-8-sig"))), hashlib.sha256(raw).hexdigest()


def save_document(name, doc, revision):
    file = p.project_path(name)
    previous = hashlib.sha256(file.read_bytes()).hexdigest() if file.is_file() else None
    if previous != revision:
        raise p.ConflictError("同名プロジェクトが存在するか更新されています。読み込み直すか、別の名前にしてください。")
    doc = clean_document(doc)
    raw = (json.dumps(doc, ensure_ascii=False, indent=2) + "\n").encode()
    if len(raw) > MAX_DOCUMENT_BYTES:
        raise ValueError("プロジェクトJSONが大きすぎます。プロンプトを短くしてください。")
    file.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=".mv_", suffix=".tmp", dir=file.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)
        os.replace(temp, file)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)
    return {"path": p.relative(file), "revision": hashlib.sha256(raw).hexdigest(), "project": doc}


def plan_parts(doc, total, sr):
    result = []
    for i, part in enumerate(doc["parts"], 1):
        try:
            plan = p.timeline(part, total, sr)
            a, b = plan["start_sample"], plan["end_sample"]
            if result and a != result[-1]["end_sample"]:
                raise ValueError("前Partの終了と一致する開始秒を設定してください。")
            if i < len(doc["parts"]) and (b - a) * p.FPS % sr:
                raise ValueError("最終Part以外は24fpsのフレーム境界で終了してください。")
            result.append(plan)
        except ValueError as exc:
            raise ValueError(f"Part {i}: {exc}") from exc
    return result


def output_prefix(name, index):
    p.project_path(name)
    if type(index) is not int or not 1 <= index <= MAX_PARTS:
        raise ValueError("不正なPart番号です。")
    return f"video/MiniMax_H3_MusicVideo/{name}/Part_{index:03d}"


class H3MVPartProjectLoader:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"project_json": ("STRING", {"default": "H3_MV_Projects/MV_001/mv_project.json"})}}

    RETURN_TYPES = ("H3_MV_PROJECT", "AUDIO", "FLOAT", "BOOLEAN", "STRING", "STRING")
    RETURN_NAMES = ("project", "master_audio", "clip_count", "final_fit", "report", "filename_prefix")
    FUNCTION = "load"
    CATEGORY = "MiniMax H3/MusicVideo/Part Management"

    @classmethod
    def IS_CHANGED(cls, project_json):
        # Read the saved active part on every queue execution.
        return float("nan")

    def load(self, project_json):
        doc, _ = read_document(project_json)
        data = active_project(doc)
        wave, sr = p.decode_audio(p.safe_path(doc["audio"], p.AUDIO_EXT))
        plans = plan_parts(doc, int(wave.shape[-1]), sr)
        index = doc["active_part"]
        plan = plans[index - 1]
        a, b = plan["start_sample"], plan["end_sample"]
        audio = {"waveform": wave[..., a:b].unsqueeze(0), "sample_rate": sr}
        name = p.safe_path(project_json, {".json"}).parent.name
        prefix = output_prefix(name, index)
        report = (f"Part {index}/{len(plans)}; project={project_json}; "
                  f"range={a/sr:.6f}-{b/sr:.6f}s; samples={b-a} @ {sr}Hz; "
                  f"clips={len(data['clips'])}; final_fit={data['final_fit']}; "
                  f"predicted_output={plan['output_frames']}f; output={prefix}")
        print("[H3 MV Part] " + report, flush=True)
        return data, audio, float(len(data["clips"])), data["final_fit"], report, prefix
