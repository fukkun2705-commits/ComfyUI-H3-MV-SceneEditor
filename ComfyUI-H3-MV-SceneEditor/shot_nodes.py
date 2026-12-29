"""Independent transition-aware timing and lazy selectors."""
from . import project as p

CATEGORY = "MiniMax H3/MusicVideo/Scene Transition"


def audio_info(audio):
    wave = audio["waveform"]
    sr = int(audio["sample_rate"])
    samples = int(wave.shape[-1])
    if len(wave.shape) != 3 or wave.shape[0] != 1 or wave.shape[1] < 1 or sr <= 0 or samples <= 0:
        raise ValueError("H3 MV: invalid master audio.")
    return wave, sr, samples


class H3MVShotPlan:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required":{"project":("H3_MV_PROJECT",),"master_audio":("AUDIO",)}}
    RETURN_TYPES=("AUDIO","INT","STRING")
    RETURN_NAMES=("generation_audio","target_frames","report")
    FUNCTION="plan"
    CATEGORY=CATEGORY

    def plan(self,project,master_audio):
        wave,sr,samples=audio_info(master_audio)
        # Loader has already sliced the user-selected range; don't apply start/end twice.
        plan=p.timeline({**project,"start_seconds":0.0,"end_seconds":None},samples,sr)
        target=plan["target_frames"]
        generation_audio=master_audio
        # Preserve no-resampling and bounded manual-read behavior.
        if not project["final_fit"]:
            read_samples=min(samples,((plan["joined_frames"]+2*p.FPS)*sr+p.FPS-1)//p.FPS)
            generation_audio={**master_audio,"waveform":wave[..., :read_samples]} if read_samples<samples else master_audio
        transitions=[c["transition"] for c in plan["clips"]]
        lengths=[c["generated"] for c in plan["clips"]]
        prefixes=[c["prefix"] for c in plan["clips"]]
        report=(f"Final Fit={'ON' if project['final_fit'] else 'OFF'}; clips={len(lengths)}; "
                f"song={samples/sr:.6f}s ({samples} samples @ {sr}Hz); target={target}f; "
                f"transitions={transitions}; generated={lengths}; context={prefixes}; "
                f"joined={plan['joined_frames']}f; tail trim={plan['trim_frames']}f")
        print("[H3 MV Shot Plan] "+report,flush=True)
        return (generation_audio,target,report)


class H3MVShotFrames:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required":{
            "project":("H3_MV_PROJECT",),
            "target_frames":("INT",{"default":360,"min":1,"max":10000000}),
            "previous_actual_frames":("INT",{"default":0,"min":0,"max":10000000}),
            "clip_index":("INT",{"default":1,"min":1,"max":7}),
        }}
    RETURN_TYPES=("INT","FLOAT","BOOLEAN")
    RETURN_NAMES=("generated_frames","song_start_seconds","use_context")
    FUNCTION="frames"
    CATEGORY=CATEGORY

    def frames(self,project,target_frames,previous_actual_frames,clip_index):
        index=int(clip_index)
        mode=p.shot_transition(project,index)
        prefix=p.prefix_frames(project,index)
        previous=int(previous_actual_frames)
        if (index==1 and previous!=0) or (index>1 and previous<=0):
            raise ValueError(f"Clip {index}: invalid preceding actual frame count.")
        if previous<prefix:
            raise ValueError(f"Clip {index}: insufficient preceding frames for Continue.")
        fit=project["final_fit"] and index==len(project["clips"])
        if fit:
            result=p.final_generated_frames(int(target_frames)-previous,index,prefix)
        else:
            result=p.generated_frames(project["clips"][index-1]["duration"],index,prefix)
        fresh=result-prefix
        if fresh<=0:
            raise ValueError(f"Clip {index}: no fresh frames after context trim.")
        if not project["final_fit"] and previous+fresh>int(target_frames):
            raise ValueError(f"Clip {index}: manual scene exceeds selected song range.")
        start=(previous-prefix)/p.FPS
        trim=max(0,previous+fresh-int(target_frames)) if fit else 0
        print(f"[H3 MV Shot] Clip{index}: {mode.upper()}; actual previous={previous}f; "
              f"song_start={start:.6f}s; context={prefix}f; generate={result}f; "
              f"new={fresh}f; final trim={trim}f",flush=True)
        return (result,float(start),bool(prefix))


class H3MVShotContextSelect:
    """Select only one native H3 context branch; never invoke external nodes from Python."""
    @classmethod
    def INPUT_TYPES(cls):
        return {"required":{
            "use_context":("BOOLEAN",),
            "continue_latent":("LATENT",{"lazy":True}),
            "continue_trim":("INT",{"lazy":True}),
            "new_latent":("LATENT",{"lazy":True}),
        }}
    RETURN_TYPES=("LATENT","INT")
    RETURN_NAMES=("latent","trim_frames")
    FUNCTION="select"
    CATEGORY=CATEGORY

    def check_lazy_status(self,use_context,continue_latent=None,continue_trim=None,new_latent=None):
        if use_context:
            return [name for name,value in (("continue_latent",continue_latent),("continue_trim",continue_trim)) if value is None]
        return ["new_latent"] if new_latent is None else []

    def select(self,use_context,continue_latent=None,continue_trim=None,new_latent=None):
        if use_context:
            if continue_latent is None or continue_trim!=p.CONTEXT:
                raise ValueError(f"H3 MV Continue: native context must return {p.CONTEXT} prefix frames, got {continue_trim!r}.")
            return (continue_latent,int(continue_trim))
        if new_latent is None:
            raise ValueError("H3 MV New Shot: missing independent latent.")
        return (new_latent,0)
