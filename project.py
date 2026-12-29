"""Independent local MV project format and timeline validation."""
import hashlib
import json
import math
import os
import re
import tempfile
from pathlib import Path

PROJECTS = "H3_MV_Projects"
ASSETS = "H3_MV_Assets"
PROJECT_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
AUDIO_EXT = {".wav", ".mp3", ".flac", ".m4a", ".aac", ".ogg", ".opus", ".aif", ".aiff"}
FPS = 24
CONTEXT = 22
SCENE_TYPES = ("performance", "story", "story_audio")
TRANSITIONS = ("new_shot", "continue")


def input_root():
    import folder_paths
    return Path(folder_paths.get_input_directory()).resolve()


def safe_path(value, extensions=None, must_exist=True):
    if not isinstance(value, str) or not value.strip() or len(value) > 1024:
        raise ValueError("ファイルパスが空か不正です。")
    value = value.replace("\\", "/")
    if value.startswith("/") or ":" in value or any(x in ("", ".", "..") for x in value.split("/")):
        raise ValueError("ComfyUI/input内の相対パスを指定してください。")
    root = input_root()
    p = (root / value).resolve()
    if not p.is_relative_to(root):
        raise ValueError("ComfyUI/inputの外にはアクセスできません。")
    if extensions is not None and p.suffix.lower() not in extensions:
        raise ValueError(f"対応していない形式です: {p.suffix}")
    if must_exist and not p.is_file():
        raise FileNotFoundError(f"ComfyUI/input内にファイルがありません: {value}")
    return p


def relative(path):
    return path.resolve().relative_to(input_root()).as_posix()


def project_path(name):
    if not isinstance(name, str) or not PROJECT_RE.fullmatch(name):
        raise ValueError("プロジェクト名は英数字・_・-（1〜64文字）で指定してください。")
    if name.upper() in {"CON", "PRN", "AUX", "NUL", *[f"COM{i}" for i in range(1, 10)], *[f"LPT{i}" for i in range(1, 10)]}:
        raise ValueError("Windowsの予約名は使用できません。")
    p = safe_path(f"{PROJECTS}/{name}/mv_project.json", {".json"}, False)
    if not p.is_relative_to((input_root()/PROJECTS).resolve()):
        raise ValueError("不正なプロジェクトパスです。")
    return p


def story_volume(clip, field):
    """Integer percentage; missing fields retain the default mix."""
    defaults = {"story_music_volume": 35, "story_audio_volume": 100}
    value = clip.get(field, defaults[field])
    if type(value) is not int or not 0 <= value <= 100:
        raise ValueError(f"{field}: 音量は0〜100の整数で指定してください。")
    return value


def clean_project(data, require_media=True, require_complete=True, allow_empty_audio=False):
    if not isinstance(data, dict) or data.get("version") != 1 or data.get("generation_mode") != "REF2VA":
        raise ValueError("MVプロジェクト形式が不正です（version=1 / REF2VA）。")
    audio = data.get("audio")
    if not isinstance(audio, str):
        raise ValueError("楽曲を指定してください。")
    if require_media and not (allow_empty_audio and audio == ""):
        if not audio.strip():
            raise ValueError("楽曲を指定してください。")
        audio = relative(safe_path(audio, AUDIO_EXT))
    start = data.get("start_seconds", 0)
    end = data.get("end_seconds")
    def number(v):
        return not isinstance(v, bool) and isinstance(v, (int,float)) and math.isfinite(v)
    if not number(start) or start < 0 or (end is not None and (not number(end) or end <= start)):
        raise ValueError("楽曲範囲の開始・終了秒を確認してください。")
    fit = data.get("final_fit", True)
    if not isinstance(fit, bool):
        raise ValueError("Final Fitフラグが不正です。")
    clips = data.get("clips")
    if not isinstance(clips, list) or not 1 <= len(clips) <= 7:
        raise ValueError("Clip数は1〜7にしてください。")
    out = []
    for i, c in enumerate(clips, 1):
        if not isinstance(c, dict):
            raise ValueError(f"Clip {i} の形式が不正です。")
        duration = c.get("duration")
        prompt = c.get("prompt")
        refs = c.get("references")
        # Backwards compatible: older projects had no per-clip scene type.
        scene_type = c.get("scene_type", "performance")
        if scene_type not in SCENE_TYPES:
            raise ValueError(f"Clip {i}: Scene Typeが不正です。")
        transition = c.get("transition", "new_shot" if i == 1 else "continue")
        if transition not in TRANSITIONS or (i == 1 and transition != "new_shot"):
            raise ValueError(f"Clip {i}: Scene Transitionが不正です（Clip 1はNew Shot固定）。")
        if scene_type == "story_audio" and transition != "new_shot":
            raise ValueError(f"Clip {i}: セリフ・効果音ありは検証中のためNew Shot専用です。")
        if not number(duration) or not 0 < duration <= 15:
            raise ValueError(f"Clip {i}: Durationは0より大きく15秒以下にしてください。")
        if not isinstance(prompt,str) or len(prompt) > 100000 or (require_complete and not prompt.strip()):
            raise ValueError(f"Clip {i}: プロンプトを指定してください。")
        if not isinstance(refs,list) or len(refs)>9 or (require_complete and not refs):
            raise ValueError(f"Clip {i}: 参照画像を1〜9枚指定してください。")
        refs = [relative(safe_path(r,IMAGE_EXT)) if require_media else r for r in refs]
        try:
            music_volume = story_volume(c, "story_music_volume")
            audio_volume = story_volume(c, "story_audio_volume")
        except ValueError as exc:
            raise ValueError(f"Clip {i}: {exc}") from exc
        clip = {"duration":float(duration), "prompt":prompt, "references":refs, "scene_type":scene_type, "transition":transition,
                "story_music_volume":music_volume, "story_audio_volume":audio_volume}
        # Optional editor-only target length. Generation continues to use
        # duration, which is the already-corrected, legal generation setting.
        if "requested_duration" in c:
            requested = c["requested_duration"]
            if not number(requested) or not 0 < requested <= 15:
                raise ValueError(f"Clip {i}: 希望尺は0より大きく15秒以下にしてください。")
            clip["requested_duration"] = float(requested)
        out.append(clip)
    return {"version":1,"generation_mode":"REF2VA","audio":audio,"start_seconds":float(start),
            "end_seconds":None if end is None else float(end),"final_fit":fit,"clips":out}


def read_project(path):
    p = safe_path(path, {".json"})
    if not p.is_relative_to((input_root()/PROJECTS).resolve()) or p.name != "mv_project.json":
        raise ValueError("MV専用エディターで保存されたプロジェクトを指定してください。")
    raw = p.read_bytes()
    if len(raw)>2_000_000:
        raise ValueError("プロジェクトJSONが大きすぎます。")
    data = json.loads(raw.decode("utf-8-sig"))
    if isinstance(data, dict) and data.get("version") == 2:
        from .parts import clean_document, active_project
        data = active_project(clean_document(data))
    return clean_project(data), hashlib.sha256(raw).hexdigest()


def save_project(name, data, revision):
    p = project_path(name)
    previous = hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None
    if previous != revision:
        raise ConflictError("同名プロジェクトが存在するか更新されています。読み込み直すか、別の名前にしてください。")
    data = clean_project(data)
    p.parent.mkdir(parents=True, exist_ok=True)
    raw = (json.dumps(data,ensure_ascii=False,indent=2)+"\n").encode()
    if len(raw)>2_000_000:
        raise ValueError("プロジェクトJSONが大きすぎます。プロンプトを短くしてください。")
    fd, tmp = tempfile.mkstemp(prefix=".mv_",suffix=".tmp",dir=p.parent)
    try:
        with os.fdopen(fd,"wb") as f:
            f.write(raw)
        os.replace(tmp,p)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)
    return {"path":relative(p),"revision":hashlib.sha256(raw).hexdigest(),"project":data}


class ConflictError(ValueError):
    pass


def slice_indices(project, total, sr):
    if total <= 0 or sr <= 0:
        raise ValueError("楽曲が空です。")
    a = round(project["start_seconds"]*sr)
    end = project["end_seconds"]
    b = total if end is None else round(end*sr)
    if a < 0 or a >= total or b <= a or b > total:
        raise ValueError(f"楽曲範囲を確認してください（曲長 {total/sr:.3f}秒）。")
    return a,b


def shot_transition(project, index):
    if not 1 <= index <= len(project["clips"]):
        raise ValueError(f"Clip {index}: 有効Clipがありません。")
    mode = project["clips"][index-1].get("transition", "new_shot" if index == 1 else "continue")
    if mode not in TRANSITIONS or (index == 1 and mode != "new_shot"):
        raise ValueError(f"Clip {index}: Scene Transitionが不正です。")
    return mode


def prefix_frames(project, index):
    return CONTEXT if shot_transition(project, index) == "continue" else 0


def generated_frames(duration,index,prefix=None):
    # Preserve the legacy rounding exactly for old projects (Clip1 new, then continue).
    if prefix is None:
        prefix = CONTEXT if index > 1 else 0
    n=round(float(duration)*FPS)
    if prefix == 0:
        n=max(5,n)
        return n+(5-n%17)%17
    if prefix != CONTEXT:
        raise ValueError("Unsupported Motion Context length.")
    return max(5,5+17*round((n+prefix-5)/17))


def new_frames(g,index,prefix=None):
    return g-(CONTEXT if index>1 else 0) if prefix is None else g-prefix


def final_generated_frames(remaining,index,prefix):
    if remaining <= 0:
        raise ValueError(f"Clip {index}: 先行クリップが楽曲の終端に達しています。秒数かクリップ数を減らしてください。")
    wanted = remaining+prefix
    g = 5+17*max(0,(wanted-5+16)//17)
    if g > generated_frames(15,index,prefix):
        raise ValueError(f"Clip {index}: 残り{remaining/24:.3f}秒は最終Clipの合法長上限を超えます。クリップ数または先行尺を増やしてください。")
    return g


def timeline(project, total, sr):
    a,b=slice_indices(project,total,sr)
    target=((b-a)*FPS+sr-1)//sr
    count=len(project["clips"])
    result=[]; cursor=0
    for i,c in enumerate(project["clips"],1):
        mode=shot_transition(project,i)
        prefix=prefix_frames(project,i)
        if prefix and (cursor < prefix or result[-1]["generated"] < prefix):
            raise ValueError(f"Clip {i}: Continueには直前Clipの生成映像が22フレーム以上必要です。直前Clipを長くするかNew Shotを選択してください。")
        g=generated_frames(c["duration"],i,prefix)
        if project["final_fit"] and i==count:
            g=final_generated_frames(target-cursor,i,prefix)
        f=new_frames(g,i,prefix)
        if f<=0:
            raise ValueError(f"Clip {i}: Motion Contextを除くと映像が残りません。Durationを増やしてください。")
        result.append({"index":i,"generated":g,"start":cursor,"end":cursor+f,
                       "transition":mode,"prefix":prefix,"song_start":cursor-prefix})
        cursor+=f
    if not project["final_fit"] and cursor>target:
        raise ValueError("手動設定の総映像尺が楽曲範囲より長くなっています。")
    return {"target_frames":target,"joined_frames":cursor,"output_frames":target if project["final_fit"] else cursor,
            "trim_frames":cursor-target if project["final_fit"] else 0,"clips":result,
            "start_sample":a,"end_sample":b}


def decode_audio(path):
    # ComfyUI's own audio decoder returns [channels, samples], samplerate.
    from comfy_extras.nodes_audio import load
    waveform,sr=load(str(path))
    if len(waveform.shape)!=2 or waveform.shape[0]<1 or waveform.shape[-1]<1 or int(sr)<=0:
        raise ValueError("楽曲をデコードできませんでした。")
    return waveform,int(sr)
