from .parts import H3MVPartProjectLoader
from .nodes import H3MVProjectLoader, H3MVProjectClip, H3MVSceneConditioning
from .shot_nodes import H3MVShotPlan, H3MVShotFrames, H3MVShotContextSelect
from . import routes
NODE_CLASS_MAPPINGS={"H3MVPartProjectLoader":H3MVPartProjectLoader,"H3MVProjectLoader":H3MVProjectLoader,"H3MVProjectClip":H3MVProjectClip,"H3MVSceneConditioning":H3MVSceneConditioning,"H3MVShotPlan":H3MVShotPlan,"H3MVShotFrames":H3MVShotFrames,"H3MVShotContextSelect":H3MVShotContextSelect}
NODE_DISPLAY_NAME_MAPPINGS={"H3MVPartProjectLoader":"H3 MV Part Project Loader","H3MVProjectLoader":"H3 MV Project Loader","H3MVProjectClip":"H3 MV Project Clip","H3MVSceneConditioning":"H3 MV Scene Conditioning","H3MVShotPlan":"H3 MV Shot Plan","H3MVShotFrames":"H3 MV Shot Frames","H3MVShotContextSelect":"H3 MV Shot Context Select"}
__all__=["NODE_CLASS_MAPPINGS","NODE_DISPLAY_NAME_MAPPINGS"]
from .story_audio import H3MVStorySceneConditioning,H3MVStoryLatentSelect,H3MVStoryAudioSegment,H3MVStoryMix
NODE_CLASS_MAPPINGS.update({c.__name__:c for c in (H3MVStorySceneConditioning,H3MVStoryLatentSelect,H3MVStoryAudioSegment,H3MVStoryMix)})
NODE_DISPLAY_NAME_MAPPINGS.update({"H3MVStorySceneConditioning":"H3 MV Story Scene Conditioning","H3MVStoryLatentSelect":"H3 MV Story AV Select","H3MVStoryAudioSegment":"H3 MV Story Audio Segment","H3MVStoryMix":"H3 MV Story Audio Mix"})
