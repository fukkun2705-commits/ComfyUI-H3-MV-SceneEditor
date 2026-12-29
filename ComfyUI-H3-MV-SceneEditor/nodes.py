"""MV-only project loader. No modifications to existing nodes."""
from . import project as p

CATEGORY="MiniMax H3/MusicVideo/Scene Editor"


class H3MVProjectLoader:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required":{"project_json":("STRING",{"default":"H3_MV_Projects/MV_001/mv_project.json"})}}
    RETURN_TYPES=("H3_MV_PROJECT","AUDIO","FLOAT","BOOLEAN","STRING")
    RETURN_NAMES=("project","master_audio","clip_count","final_fit","report")
    FUNCTION="load"
    CATEGORY=CATEGORY

    @classmethod
    def IS_CHANGED(cls, project_json):
        # Always reload the saved project and its source assets at queue time.
        return float("nan")

    def load(self, project_json):
        data,rev=p.read_project(project_json)
        wave,sr=p.decode_audio(p.safe_path(data["audio"],p.AUDIO_EXT))
        total=int(wave.shape[-1])
        plan=p.timeline(data,total,sr)
        a,b=plan["start_sample"],plan["end_sample"]
        audio={"waveform":wave[...,a:b].unsqueeze(0),"sample_rate":sr}
        report=(f"MV Project: {project_json}; audio={data['audio']}; "
                f"range={a/sr:.6f}-{b/sr:.6f}s; clips={len(data['clips'])}; "
                f"final_fit={data['final_fit']}; predicted_output={plan['output_frames']}f")
        print("[H3 MV Scene Editor] "+report)
        return (data,audio,float(len(data["clips"])),data["final_fit"],report)


class H3MVProjectClip:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required":{"project":("H3_MV_PROJECT",),
                            "clip_index":("INT",{"default":1,"min":1,"max":7})}}
    RETURN_TYPES=("STRING","FLOAT")+("IMAGE",)*9
    RETURN_NAMES=("prompt","duration")+tuple(f"ref_image_{i}" for i in range(9))
    FUNCTION="load"
    CATEGORY=CATEGORY

    def load(self,project,clip_index):
        import torch
        import numpy as np
        from PIL import Image,ImageOps
        if clip_index>len(project["clips"]):
            # Final Fit preflight needs inactive durations, not actual media.
            blank=torch.zeros((1,64,64,3),dtype=torch.float32)
            return ("",2.0,blank,blank,blank,None,None,None,None,None,None)
        c=project["clips"][clip_index-1]
        images=[]
        for ref in c["references"]:
            with Image.open(p.safe_path(ref,p.IMAGE_EXT)) as im:
                arr=np.array(ImageOps.exif_transpose(im).convert("RGB"),dtype=np.float32)/255
            images.append(torch.from_numpy(arr).unsqueeze(0))
        # Preserve the reference-slot contract for 1–2 images.
        while len(images)<3: images.append(images[-1])
        images.extend([None]*(9-len(images)))
        return (c["prompt"],c["duration"],*images)


class H3MVSceneConditioning:
    """Per-clip generator prompt/audio; never changes the master output audio."""

    STORY_GUIDANCE = (
        "This is a non-singing narrative or visual scene. "
        "If people are visible, they do not sing or lip-sync to the song. "
        "Their facial expressions remain natural and expressive, with movements "
        "appropriate to the action and emotion of the scene."
    )

    @classmethod
    def INPUT_TYPES(cls):
        return {"required":{
            "project":("H3_MV_PROJECT",),
            "prompt":("STRING", {"forceInput":True}),
            "generation_audio":("AUDIO",),
            "clip_index":("INT", {"default":1,"min":1,"max":7}),
        }}
    RETURN_TYPES=("STRING","AUDIO")
    RETURN_NAMES=("prompt","generation_audio")
    FUNCTION="run"
    CATEGORY=CATEGORY

    def run(self,project,prompt,generation_audio,clip_index):
        if not 1 <= clip_index <= len(project["clips"]):
            raise ValueError(f"Clip {clip_index}: Scene Type requested for an inactive clip.")
        scene_type=project["clips"][clip_index-1].get("scene_type","performance")
        if scene_type not in p.SCENE_TYPES:
            raise ValueError(f"Clip {clip_index}: invalid scene_type {scene_type!r}")
        if scene_type=="story_audio":
            raise ValueError("セリフ・効果音ありには対応するMiniMax H3 Music Video Studioワークフローを使用してください。")
        if scene_type=="performance":
            print(f"[H3 MV Scene Type] Clip{clip_index}: PERFORMANCE; generation audio=unchanged",flush=True)
            return (prompt,generation_audio)
        # Silence only this clip's generator input. Keep the exact original generation
        # timeline (including start offset, any context and guard samples), sample rate,
        # channels, dtype and device. Do not write to the original waveform.
        import torch
        wave=generation_audio["waveform"]
        sr=generation_audio["sample_rate"]
        if wave.ndim!=3 or wave.shape[-1]<1 or sr<=0:
            raise ValueError(f"Clip {clip_index}: invalid generation audio.")
        silent={**generation_audio,"waveform":torch.zeros_like(wave)}
        effective_prompt=prompt.rstrip()+"\n\n"+self.STORY_GUIDANCE
        print(f"[H3 MV Scene Type] Clip{clip_index}: STORY; generation audio=SILENCE; samples={wave.shape[-1]}; sample_rate={sr}; master output unchanged",flush=True)
        return (effective_prompt,silent)
