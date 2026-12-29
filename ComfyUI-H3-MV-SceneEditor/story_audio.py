"""Experimental opt-in native H3 dialogue/SFX generation, independent of external nodes."""
from .nodes import H3MVSceneConditioning, CATEGORY
from . import project as p

def enabled(project, index):
    return 1 <= index <= len(project["clips"]) and project["clips"][index-1]["scene_type"] == "story_audio"


class H3MVStorySceneConditioning(H3MVSceneConditioning):
    def run(self, project, prompt, generation_audio, clip_index):
        if not enabled(project, clip_index):
            return super().run(project, prompt, generation_audio, clip_index)
        if p.shot_transition(project, clip_index) != "new_shot":
            raise ValueError("Story + Audio requires New Shot.")
        guidance = (
            "This is a narrative scene, not a musical performance. Generate synchronized "
            "natural diegetic sound, spoken dialogue only if specified, and specified "
            "sound effects. Do not sing or lip-sync to music. Do not generate background "
            "music, a musical score, or narration unless explicitly requested as spoken dialogue. "
            "Match visible mouth movements and actions to the specified speech and sound effects."
        )
        print(f"[H3 MV Story Audio] Clip{clip_index}: FREE AV generation; no song conditioning", flush=True)
        return (prompt.rstrip()+"\n\n"+guidance, generation_audio)


class H3MVStoryLatentSelect:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"project": ("H3_MV_PROJECT",),
            "clip_index": ("INT", {"default":1, "min":1,"max":7}),
            "conditioned": ("LATENT", {"lazy":True}),
            "free_av": ("LATENT", {"lazy":True})}}
    RETURN_TYPES=("LATENT",)
    RETURN_NAMES=("latent",)
    FUNCTION="select"
    CATEGORY=CATEGORY
    def check_lazy_status(self,project,clip_index,conditioned=None,free_av=None):
        return (["free_av"] if free_av is None else []) if enabled(project,clip_index) else (["conditioned"] if conditioned is None else [])
    def select(self,project,clip_index,conditioned=None,free_av=None):
        free=enabled(project,clip_index)
        if free and p.shot_transition(project,clip_index)!="new_shot":
            raise ValueError("Story + Audio requires New Shot.")
        value=free_av if free else conditioned
        if value is None:
            raise ValueError("Selected AV latent missing.")
        return (value,)


class H3MVStoryAudioSegment:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required":{"audio":("AUDIO",),"generated_frames":("INT",{"forceInput":True}),
            "song_start_seconds":("FLOAT",{"forceInput":True})}}
    RETURN_TYPES=("H3_MV_STORY_AUDIO",)
    RETURN_NAMES=("segment",)
    FUNCTION="segment"
    CATEGORY=CATEGORY
    def segment(self,audio,generated_frames,song_start_seconds):
        # New Shot only: no 22f prefix. Retain actual preceding count from ShotFrames.
        start=round(song_start_seconds*p.FPS)
        if start<0 or abs(song_start_seconds*p.FPS-start)>1e-4 or generated_frames<1:
            raise ValueError("Story audio invalid frame positions.")
        return ((audio,start,int(generated_frames)),)


def mix_segment(master, sr, audio, audio_sr, start_frame, frames, music_volume=35, audio_volume=100):
    """CPU PCM only; master outside this clip is untouched. No global normalization."""
    import math
    import numpy as np
    from scipy.signal import resample_poly
    music_volume=p.story_volume({"story_music_volume":music_volume},"story_music_volume")
    audio_volume=p.story_volume({"story_audio_volume":audio_volume},"story_audio_volume")
    if int(sr)<=0 or int(audio_sr)<=0 or audio.ndim!=2 or audio.shape[0] not in (1,2) or audio.shape[-1]==0 or not np.isfinite(audio).all():
        raise ValueError("Story audio invalid decoded PCM.")
    if master.ndim!=2 or master.shape[0] not in (1,2):
        raise ValueError("Story audio supports mono/stereo master only.")
    start=round(start_frame*sr/p.FPS)
    end=round((start_frame+frames)*sr/p.FPS)
    wanted=end-start
    if not 0<=start<master.shape[-1] or wanted<=0:
        raise ValueError("Story audio segment outside master range.")
    delta=audio.shape[-1]/audio_sr-frames/p.FPS
    if abs(delta)>0.25:
        raise ValueError(f"Story audio duration mismatch {delta:+.3f}s; check H3 audio VAE output.")
    if sr!=audio_sr:
        d=math.gcd(sr,audio_sr)
        audio=resample_poly(audio,sr//d,audio_sr//d,axis=-1)
    if audio.shape[0]!=master.shape[0]:
        audio=np.repeat(audio,2,axis=0) if master.shape[0]==2 else audio.mean(axis=0,keepdims=True)
    audio=np.pad(audio,((0,0),(0,max(0,wanted-audio.shape[-1]))))[...,:wanted]
    length=min(wanted,master.shape[-1]-start)
    audio=audio[...,:length]
    # 80ms ramps only within the clip, preserving other clips. Apply the selected
    # independent gains. Bound sum using per-sample headroom.
    envelope=np.ones(length,dtype=np.float32)
    ramp=min(round(sr*.08),length//2)
    if ramp:
        fade=np.linspace(0,1,ramp,dtype=np.float32)
        envelope[:ramp]=fade
        envelope[-ramp:]=fade[::-1]
    else:
        envelope[:]=0
    original=master[...,start:start+length]
    bed=original*(1-(1-music_volume/100)*envelope)
    mixed=bed+audio*envelope*(audio_volume/100)
    # Scale only samples that would clip; use linked stereo gain.
    peak=np.maximum(1,np.max(np.abs(mixed),axis=0,keepdims=True))
    master[...,start:start+length]=mixed/peak
    return length,delta


class H3MVStoryMix:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required":{"project":("H3_MV_PROJECT",),"master_audio":("AUDIO",),
            **{f"clip_{i}":("H3_MV_STORY_AUDIO",{"lazy":True}) for i in range(1,8)}}}
    RETURN_TYPES=("AUDIO",)
    RETURN_NAMES=("mixed_audio",)
    FUNCTION="mix"
    CATEGORY=CATEGORY
    def check_lazy_status(self, project, master_audio, **clips):
        return [f"clip_{i}" for i in range(1,8) if enabled(project,i) and clips.get(f"clip_{i}") is None]
    def mix(self,project,master_audio,**clips):
        active=[i for i in range(1,8) if enabled(project,i)]
        if not active:
            return (master_audio,)
        import torch
        wave=master_audio["waveform"]
        sr=int(master_audio["sample_rate"])
        if wave.ndim!=3 or wave.shape[0]!=1:
            raise ValueError("Story audio requires one master audio batch.")
        master=wave[0].detach().cpu().float().numpy().copy()
        last_end=0
        for i in active:
            if clips.get(f"clip_{i}") is None:
                raise ValueError(f"Clip {i}: missing generated audio.")
            audio,start,frames=clips[f"clip_{i}"]
            w=audio["waveform"]
            if w.ndim!=3 or w.shape[0]!=1 or start<last_end:
                raise ValueError("Story audio invalid batch or overlapping clips.")
            music_volume=p.story_volume(project["clips"][i-1],"story_music_volume")
            audio_volume=p.story_volume(project["clips"][i-1],"story_audio_volume")
            length,delta=mix_segment(master,sr,w[0].detach().cpu().float().numpy(),int(audio["sample_rate"]),start,frames,music_volume,audio_volume)
            last_end=start+frames
            print(f"[H3 MV Story Mix] Clip{i}: start={start/p.FPS:.6f}s; generated={frames}f; mixed={length} samples; decoded delta={delta:+.4f}s; master gain={music_volume}%; story gain={audio_volume}%",flush=True)
        return ({**master_audio,"waveform":torch.from_numpy(master).unsqueeze(0)},)
