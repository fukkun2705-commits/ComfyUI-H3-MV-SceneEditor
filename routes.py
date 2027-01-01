"""Same-origin local endpoints for the independent MV editor."""
import asyncio
import hashlib
import json
import os
import re
import shutil
import tempfile
from functools import wraps
from pathlib import Path
from aiohttp import web
from server import PromptServer
from . import project as p
from . import parts as mp
from . import merge as assembly

WEB=Path(__file__).resolve().parent/"web"
# ComfyUI automatically registers each non-static route under /api as well.
# Keep the unprefixed registration to avoid a duplicate /api prefix.
PREFIX="/h3-mv-scene-editor"
API_PREFIX="/api"+PREFIX
routes=PromptServer.instance.routes
_save_lock=asyncio.Lock()
_upload_lock=asyncio.Lock()


def endpoint(fn):
    @wraps(fn)
    async def wrapper(request):
        try:
            return await fn(request)
        except p.ConflictError as e:
            return web.json_response({"error":str(e)},status=409)
        except (ValueError,FileNotFoundError,KeyError,TypeError) as e:
            return web.json_response({"error":str(e)},status=400)
        except Exception as e:
            print(f"[H3 MV Scene Editor] {type(e).__name__}: {e}")
            return web.json_response({"error":f"処理に失敗しました: {e}"},status=500)
    return wrapper


@routes.get(PREFIX)
async def index(request):
    # Legacy bookmarks stay usable while ComfyUI serves unprefixed routes.
    if request.path == PREFIX:
        query=request.rel_url.raw_query_string
        location=API_PREFIX+("?" + query if query else "")
        raise web.HTTPFound(location=location,headers={"Cache-Control":"no-cache"})
    return web.FileResponse(WEB/"index.html",headers={"Cache-Control":"no-cache"})


@routes.get(PREFIX+"/app.js")
async def script(request):
    return web.FileResponse(WEB/"app.js",headers={"Cache-Control":"no-cache"})


@routes.get(PREFIX+"/style.css")
async def style(request):
    return web.FileResponse(WEB/"style.css",headers={"Cache-Control":"no-cache"})


def inventory():
    root=p.input_root()
    audios=[];images=[];projects=[];legacy=[]
    for f in root.rglob("*"):
        if f.name.startswith(".upload_") or not f.is_file() or not f.resolve().is_relative_to(root):
            continue
        rel=f.relative_to(root).as_posix()
        if f.suffix.lower() in p.AUDIO_EXT: audios.append(rel)
        elif f.suffix.lower() in p.IMAGE_EXT: images.append(rel)
        elif rel.startswith(p.PROJECTS+"/") and f.name=="mv_project.json":
            pieces=rel.split("/")
            if len(pieces)==3 and p.PROJECT_RE.fullmatch(pieces[1]):projects.append(pieces[1])
        elif rel.startswith("H3_Scene_Projects/") and f.name=="scenes.json":
            legacy.append(rel)
    return {k:sorted(v,key=str.casefold) for k,v in dict(audio=audios,images=images,projects=projects,legacy=legacy).items()}


@routes.get(PREFIX+"/api/files")
@endpoint
async def files(request):
    return web.json_response(await asyncio.to_thread(inventory))


@routes.get(PREFIX+"/api/asset")
@endpoint
async def asset(request):
    path=p.safe_path(request.query.get("path"),p.AUDIO_EXT|p.IMAGE_EXT)
    return web.FileResponse(path,headers={"Cache-Control":"no-cache"} if path.suffix.lower() in p.IMAGE_EXT else None)


def audio_info(name):
    import numpy as np
    path=p.safe_path(name,p.AUDIO_EXT)
    wave,sr=p.decode_audio(path)
    samples=int(wave.shape[-1])
    n=min(2400,samples)
    # Peaks across all channels; no audio samples are returned to the browser.
    data=wave.detach().cpu().numpy()
    edges=np.linspace(0,samples,n+1,dtype=np.int64)
    peaks=[]
    for i in range(n):
        part=data[:,edges[i]:edges[i+1]]
        peaks.append(min(1.0,float(np.max(np.abs(part)))))
    return {"sample_rate":sr,"samples":samples,"duration":samples/sr,"peaks":peaks}


@routes.get(PREFIX+"/api/audio-info")
@endpoint
async def info(request):
    return web.json_response(await asyncio.to_thread(audio_info,request.query.get("path")))


@routes.get(PREFIX+"/api/project")
@endpoint
async def load(request):
    path=p.project_path(request.query.get("name"))
    data,rev=mp.read_document(p.relative(path))
    return web.json_response({"project":data,"revision":rev,"path":p.relative(path)})


@routes.post(PREFIX+"/api/project")
@endpoint
async def save(request):
    body=await request.json()
    data=mp.clean_document(body.get("project"))
    # Save editor drafts independently of generation readiness. Media paths
    # and schema remain validated; active-part loader still validates strictly.
    plans=[]
    warning=""
    if data["audio"]:
        info=await asyncio.to_thread(audio_info,data["audio"])
        try:
            plans=mp.plan_parts(data,info["samples"],info["sample_rate"])
        except ValueError as exc:
            if len(data["parts"]) > 1:
                raise
            warning=str(exc)
    else:
        warning="楽曲を選択してください。"
    async with _save_lock:
        result=await asyncio.to_thread(mp.save_document,body.get("name"),data,body.get("revision"))
    result["timeline"]=plans[data["active_part"]-1] if plans else None
    result["part_timelines"]=plans
    result["warning"]=warning
    return web.json_response(result)


def import_mv_settings(raw):
    # A settings file is an editable draft, not a command to write a project.
    # Accept both the existing mv_project.json and portable exported JSON.
    if len(raw) > mp.MAX_DOCUMENT_BYTES:
        raise ValueError("MV設定JSONが大きすぎます（2MBまで）。")
    src = json.loads(raw.decode("utf-8-sig"))
    data = mp.clean_document(src)
    name = src.get("project_name", "MV_Imported")
    try:
        p.project_path(name)
    except (TypeError, ValueError):
        name = "MV_Imported"
    suggested = name
    index = 0
    while p.project_path(suggested).exists():
        index += 1
        suffix = "_Import" if index == 1 else f"_Import{index}"
        suggested = name[:64-len(suffix)] + suffix
    if not data["audio"]:
        return {"project": data, "project_name": name, "suggested_name": suggested,
                "audio_info": None, "warning": "楽曲を選択してください。"}
    info = audio_info(data["audio"])
    sr, total = info["sample_rate"], info["samples"]
    previous = None
    for i, part in enumerate(data["parts"], 1):
        a, b = p.slice_indices(part, total, sr)
        if previous is not None and a != previous:
            raise ValueError(f"Part {i}: 楽曲範囲が前Partから連続していません。")
        if i < len(data["parts"]) and (b-a)*p.FPS % sr:
            raise ValueError(f"Part {i}: Part境界が24fpsのフレーム境界にありません。")
        previous = b
    # Incomplete/temporarily invalid clip allocation can be restored and edited
    # before the normal save/generation validation. Invalid media/ranges cannot.
    warning = ""
    try:
        mp.plan_parts(data, total, sr)
    except ValueError as exc:
        warning = str(exc)
    return {"project": data, "project_name": name, "suggested_name": suggested,
            "audio_info": info, "warning": warning}


@routes.post(PREFIX+"/api/settings-import")
@endpoint
async def settings_import(request):
    if request.content_length is not None and request.content_length > mp.MAX_DOCUMENT_BYTES:
        raise ValueError("MV設定JSONが大きすぎます（2MBまで）。")
    raw = await request.read()
    return web.json_response(await asyncio.to_thread(import_mv_settings, raw))


@routes.get(PREFIX+"/api/merge-files")
@endpoint
async def merge_files(request):
    return web.json_response(await asyncio.to_thread(
        assembly.list_files, request.query.get("name"), request.query.get("revision")
    ))


@routes.post(PREFIX+"/api/merge")
@endpoint
async def merge(request):
    body = await request.json()
    if not isinstance(body, dict):
        raise ValueError("結合設定の形式が不正です。")
    result = await asyncio.to_thread(
        assembly.merge_parts, body.get("name"), body.get("revision"), body.get("selections")
    )
    return web.json_response(result)


@routes.get(PREFIX+"/api/import")
@endpoint
async def import_legacy(request):
    f=p.safe_path(request.query.get("path"),{".json"})
    if not f.is_relative_to((p.input_root()/"H3_Scene_Projects").resolve()) or f.name!="scenes.json":
        raise ValueError("既存Scene Editorのscenes.jsonを選択してください。")
    data=json.loads(f.read_text(encoding="utf-8-sig"))
    if data.get("generation_mode","REF2VA")!="REF2VA":
        raise ValueError("REF2VAプロジェクトのみ取り込めます。")
    active=sorted([c for c in data["clips"] if c.get("enabled") is True],key=lambda c:c["clip"])
    if not 1<=len(active)<=7:raise ValueError("有効Clipがありません。")
    # Import into a NEW draft; never write to older projects.
    clips=[{"duration":c["duration"],"prompt":c["prompt"],"references":c["references"],"scene_type":"performance","transition":"new_shot" if i==0 else "continue"} for i,c in enumerate(active)]
    return web.json_response({"clips":clips})


def image_filename(name, ext):
    # Accept portable Windows filenames, but never a path or an extension change.
    if (not name or name in (".","..") or name.startswith(".upload_")
        or any(ord(ch)<32 or ch in '<>:"/\\|?*' for ch in name)
        or name.endswith((" ",".")) or name.startswith(" ")
        or len(name.encode("utf-8"))>255 or len(name.encode("utf-16-le"))>510
        or Path(name).suffix.lower()!=ext):
        raise ValueError("画像のファイル名が不正です。拡張子は変更せず、別名を指定してください。")
    if re.fullmatch(r"CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³]",name.split(".")[0].rstrip().upper()):
        raise ValueError("Windowsの予約名は使用できません。")
    return name


def file_digest(path):
    sha=hashlib.sha256()
    with open(path,"rb") as f:
        for chunk in iter(lambda:f.read(1024*1024),b""):
            sha.update(chunk)
    return sha.hexdigest()


def existing_image_name(folder, name):
    matches=[f for f in folder.iterdir() if f.name.casefold()==name.casefold()]
    if len(matches)>1:
        raise ValueError("大文字・小文字のみ異なる同名ファイルがあります。別名を指定してください。")
    if not matches:
        return None
    f=matches[0]
    if f.is_symlink() or not f.is_file():
        raise ValueError("同名のフォルダーまたはリンクがあります。別名を指定してください。")
    # Do not silently follow an external asset path.
    p.relative(f)
    return f


def suggest_image_name(folder,name):
    ext=Path(name).suffix
    stem=Path(name).stem
    used={f.name.casefold() for f in folder.iterdir()}
    for i in range(1,10000):
        extra="_修正版"+("" if i==1 else "_"+str(i))+ext
        short=stem
        while len((short+extra).encode("utf-8"))>255 or len((short+extra).encode("utf-16-le"))>510:
            short=short[:-1]
        proposed=short+extra
        if proposed.casefold() not in used:
            return proposed
    raise ValueError("別名を指定してください。")


def save_new_image(temp,destination):
    # Exclusive creation (no accidental overwrite), including filesystems
    # without hard-link support. The input has already passed image validation.
    with open(destination,"xb") as out:
        try:
            with open(temp,"rb") as src:
                shutil.copyfileobj(src,out)
            out.flush()
        except Exception:
            out.close()
            destination.unlink(missing_ok=True)
            raise


def commit_image(temp,folder,name,ext,action,expected):
    name=image_filename(name,ext)
    incoming=file_digest(temp)
    existing=existing_image_name(folder,name)
    if existing is None:
        if action=="overwrite":
            raise ValueError("確認した元画像が見つかりません。もう一度アップロードしてください。")
        try:
            save_new_image(temp,folder/name)
        except FileExistsError:
            existing=existing_image_name(folder,name)
            if existing is None:
                raise ValueError("保存中にファイル名が変更されました。もう一度お試しください。")
        else:
            return {"path":p.relative(folder/name),"result":"saved"},200
    digest=file_digest(existing)
    if incoming==digest:
        return {"path":p.relative(existing),"result":"reused"},200
    if action=="overwrite" and expected==digest:
        os.replace(temp,existing)
        return {"path":p.relative(existing),"result":"overwritten"},200
    # A normal upload, a rename to another occupied name, or an overwrite
    # whose target changed after preview must never overwrite implicitly.
    return {"error":"同名の画像が存在します。",
            "conflict":{"path":p.relative(existing),"name":existing.name,
                        "sha256":digest,"suggested_name":suggest_image_name(folder,existing.name),
                        "changed":action=="overwrite"}},409


@routes.post(PREFIX+"/api/upload")
@endpoint
async def upload(request):
    reader=await request.multipart()
    field=await reader.next()
    if field is None or field.name!="file" or not field.filename:
        raise ValueError("ファイルを指定してください。")
    name=field.filename.replace("\\","/").split("/")[-1]
    if any(ch in name for ch in '<>:"/\\|?*') or name.endswith((" ",".")) or not name:
        raise ValueError("不正なファイル名です。")
    ext=Path(name).suffix.lower()
    kind="audio" if ext in p.AUDIO_EXT else "images" if ext in p.IMAGE_EXT else None
    if kind is None:raise ValueError("対応外のファイル形式です。")
    limit=128*1024*1024 if kind=="audio" else 32*1024*1024
    folder=p.safe_path(f"{p.ASSETS}/{kind}/placeholder{ext}",{ext},False).parent
    folder.mkdir(parents=True,exist_ok=True)
    fd,temp=tempfile.mkstemp(prefix=".upload_",suffix=ext,dir=folder)
    total=0
    try:
        with os.fdopen(fd,"wb") as f:
            while True:
                b=await field.read_chunk()
                if not b:break
                total+=len(b)
                if total>limit:raise ValueError("ファイル容量が上限を超えています。")
                f.write(b)
        if total==0:raise ValueError("ファイルが空です。")
        if kind=="images":
            from PIL import Image
            with Image.open(temp) as im:im.verify()
            action=request.query.get("action","")
            if action not in ("","rename","overwrite"):
                raise ValueError("画像保存方法が不正です。")
            target=request.query.get("name",name) if action else name
            expected=request.query.get("expected","")
            if action=="overwrite" and not re.fullmatch(r"[0-9a-f]{64}",expected):
                raise ValueError("元画像の確認情報がありません。")
            async with _upload_lock:
                result,code=await asyncio.to_thread(commit_image,temp,folder,target,ext,action,expected)
            return web.json_response(result,status=code)
        # Leave the existing audio-upload behavior unchanged.
        await asyncio.to_thread(p.decode_audio,Path(temp))
        async with _upload_lock:
            destination=folder/name
            counter=1
            while destination.exists():
                destination=folder/f"{Path(name).stem}_{counter}{ext}";counter+=1
            os.replace(temp,destination)
        return web.json_response({"path":p.relative(destination)})
    finally:
        if os.path.exists(temp):os.unlink(temp)
