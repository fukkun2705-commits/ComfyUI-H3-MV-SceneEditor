"use strict";
const BASE="/api/h3-mv-scene-editor", $=id=>document.getElementById(id);
const colors=["#346ca5","#4c8393","#7b679b","#a76b58","#557b54","#927744","#667aab"];
const emptyClip=(index=0)=>({duration:5,prompt:"",references:[],scene_type:"performance",story_music_volume:35,story_audio_volume:100,transition:index===0?"new_shot":"continue"});
const sceneLabel=mode=>mode==="story_audio"?"Story + Audio":mode==="story"?"Story":"Performance";
const sceneLabelJa=mode=>mode==="story_audio"?"セリフ・効果音":mode==="story"?"イメージ":"歌唱";
const S={files:{audio:[],images:[],projects:[],legacy:[]},clips:Array.from({length:7},(_,i)=>emptyClip(i)),count:3,selected:0,info:null,audio:"",start:0,end:null,fit:true,loadedName:null,revision:null,path:"",dirty:false,loading:false,seq:0,parts:[],activePart:0};
const audio=$("audio");
const M={data:null,name:null,revision:null,selections:[],busy:false};
let clipDurationEdited=false;
// Browser-local preference only. The saved active_part remains authoritative.
const LAST_PROJECT_KEY="h3-mv-scene-editor.last-project.v1";
function lastProject(){try{return localStorage.getItem(LAST_PROJECT_KEY)||"";}catch{return "";}}
function rememberProject(name){try{localStorage.setItem(LAST_PROJECT_KEY,name);}catch{/* Storage may be disabled; manual loading still works. */}}

// Suggest the first unused MV number, with case-insensitive collision checks.
function nextProjectName(){
 const used=new Set(S.files.projects.map(n=>n.toLowerCase()));
 for(let i=1;;i++){
  const name="MV_"+String(i).padStart(3,"0");
  if(!used.has(name.toLowerCase()))return name;
 }
}
// Keep native step=1 for integer spinner steps; manual input accepts tenths.
function manualDuration(v){return Math.max(1,Math.min(15,Math.round(v*10)/10));}
function status(msg="",bad=false){$("status").textContent=msg;$("status").className=bad?"error":"good";}
function dirty(){S.dirty=true;$("saveStatus").textContent="未保存の変更があります。保存してからComfyUIで実行してください。";$("copyPath").disabled=true;refreshMergeControls();}
function activeReady(){return !!S.info&&!calc().error&&completePart(snapshotActive());}
function clean(){S.dirty=false;$("path").value=S.path;$("copyPath").disabled=!S.path;$("saveStatus").textContent=S.path?(!S.info?"下書き保存済み — Master Songを選択してください。":calc().error?"下書き保存済み — Clip尺を調整してください。":activeReady()?"保存済み — Part "+(S.activePart+1)+" を生成できます。このパスをワークフローに指定してください。":"下書き保存済み — 選択Partの未設定項目を入力してください。"):"プロジェクトを登録または保存してください。";refreshMergeControls();}
async function api(path,options={}){const r=await fetch(BASE+"/api/"+path,options);const d=await r.json();if(!r.ok)throw new Error(d.error||r.statusText);return d;}
const assetVersions=new Map();
function asset(path){return BASE+"/api/asset?path="+encodeURIComponent(path)+(assetVersions.has(path)?"&v="+assetVersions.get(path):"");}
function fill(select,items,placeholder,selected=""){select.replaceChildren(new Option(placeholder,""));for(const x of items)select.add(new Option(x,x));if(selected&&!items.includes(selected))select.add(new Option(selected,selected));select.value=selected;}
async function refresh(){const previous=$("projectList").value;S.files=await api("files");fill($("song"),S.files.audio,"楽曲を選択",S.audio);fill($("imagePicker"),S.files.images,"参照画像を選択");fill($("projectList"),S.files.projects,"プロジェクトを選択",S.loadedName||previous);}
function roundEven(x){const z=Math.floor(x),f=x-z;return Math.abs(f-.5)<1e-10?(z%2===0?z:z+1):Math.round(x);}
function contextFrames(i){return i>0&&S.clips[i].transition==="continue"?22:0;}
function transitionLabel(mode){return mode==="new_shot"?"別ショット":"継続";}
function generate(d,i){const n=roundEven(d*24),prefix=contextFrames(i);if(prefix===0){const b=Math.max(5,n);return b+(5-b%17+17)%17;}return Math.max(5,5+17*roundEven((n+prefix-5)/17));}
function num(v,fallback=0){const n=Number(v);return Number.isFinite(n)?n:fallback;}
function endSec(){return S.end===null?(S.info?.duration||0):S.end;}
function range(){return Math.max(0,endSec()-S.start);}
function seconds(v){return Number(v).toFixed(3);}
function time(v){v=Math.max(0,v);const m=Math.floor(v/60),s=v-m*60;return String(m).padStart(2,"0")+":"+s.toFixed(3).padStart(6,"0");}
function calcRaw(durations=null){
 const a=[],target=S.info?Math.ceil((Math.min(S.info.samples,S.end===null?S.info.samples:roundEven(S.end*S.info.sample_rate))-roundEven(S.start*S.info.sample_rate))*24/S.info.sample_rate):0;
 let cursor=0,error="";
 if(S.info&&(target<1||S.start<0||endSec()>S.info.duration+1e-7))error="楽曲範囲を確認してください。";
 for(let i=0;i<S.count;i++){
  let dur=durations===null?S.clips[i].duration:durations[i],g=generate(dur,i),remaining=target-cursor,prefix=contextFrames(i);
  if(prefix&&(cursor<prefix||a[i-1].generated<prefix))error=error||"Clip "+(i+1)+" のContinueには直前Clipの生成映像が22f以上必要です。";
  if(!(dur>0&&dur<=15))error=error||"Clip "+(i+1)+" のDurationは0より大きく15秒以下にしてください。";
  if(S.info&&S.fit&&i===S.count-1){
   if(remaining<=0)error=error||"先行Clipが曲末に達しています。Clip数や先行尺を減らしてください。";
   else{let wanted=remaining+prefix;g=5+17*Math.max(0,Math.ceil((wanted-5)/17));if(g>generate(15,i))error=error||"最終Clipが15秒設定の合法長上限を超えます。Clip数か先行尺を増やしてください。";}
  }
  const f=g-prefix;if(f<=0)error=error||"Clip "+(i+1)+" が短すぎます。";
  const outputEnd=(S.info&&S.fit&&i===S.count-1&&remaining>0)?target:cursor+Math.max(0,f);
  a.push({i,start:cursor,end:outputEnd,generated:g,rawEnd:cursor+Math.max(0,f),prefix,songStart:cursor-prefix});
  cursor+=Math.max(0,f);
 }
 if(S.info&&!S.fit&&cursor>target)error=error||"手動Clipの総尺が楽曲範囲を超えています。";
 return {a,target,output:S.info&&S.fit?target:cursor,joined:cursor,error};
}
// Display and persistence use the same effective frame plan. The in-memory
// clip.duration remains the user's requested duration; only a saved snapshot
// maps it to the generation duration.
let timingCache=null;
function calc(){
 const original=S.clips.slice(0,S.count).map(c=>c.duration),before=calcRaw(original);
 if(!S.info)return {...before,durations:original};
 const key=JSON.stringify([S.start,S.end,S.fit,S.info.samples,S.info.sample_rate,S.info.duration,original,S.clips.slice(0,S.count).map(c=>c.transition)]);
 if(timingCache?.key===key)return timingCache.plan;
 const correction=planDurationCorrection(before,original);
 const plan=correction.error
  ?{...before,durations:original,error:before.error||correction.error}
  :{...correction.after,durations:correction.durations,maxBoundaryError:correction.afterError};
 timingCache={key,plan};
 return plan;
}
function renderSong(){
 const ready=!!S.info,multi=S.parts.length>1,last=S.activePart>=S.parts.length-1;
 $("audioInfo").textContent=ready?seconds(S.info.duration)+" 秒 · "+S.info.sample_rate+" Hz":"楽曲を選択してください";
 $("start").disabled=!ready||multi;$("end").disabled=!ready||S.end===null;$("fullEnd").disabled=!ready||!last;
 $("song").disabled=multi;$("songUpload").disabled=multi;$("fit").disabled=multi;
 $("start").max=ready?S.info.duration:0;$("end").max=ready?S.info.duration:0;
 $("start").value=multi?seconds(S.start):S.start;$("end").value=ready?endSec().toFixed(3):"";$("fullEnd").checked=S.end===null;
 $("fit").checked=S.fit;$("clipCount").value=String(S.count);
 $("play").disabled=$("rewind").disabled=$("playClip").disabled=!ready;
 $("rangeInfo").textContent=ready?"選択範囲 "+seconds(S.start)+" – "+seconds(endSec())+" 秒（"+seconds(range())+"秒）":"";
 $("waveEmpty").hidden=ready;
}
function drawWave(){
 const canvas=$("wave"),rect=canvas.getBoundingClientRect(),w=Math.max(1,Math.round(rect.width)),h=Math.max(1,Math.round(rect.height)),dpr=devicePixelRatio||1;
 canvas.width=w*dpr;canvas.height=h*dpr;const ctx=canvas.getContext("2d");ctx.scale(dpr,dpr);ctx.clearRect(0,0,w,h);
 ctx.strokeStyle="#3b4b57";ctx.beginPath();ctx.moveTo(0,h/2);ctx.lineTo(w,h/2);ctx.stroke();
 if(!S.info||range()<=0)return;
 const peaks=S.info.peaks,start=S.start/S.info.duration*peaks.length,end=endSec()/S.info.duration*peaks.length;
 ctx.fillStyle="#6cdbb6";const step=2;
 for(let x=0;x<w;x+=step){let from=Math.max(0,Math.floor(start+(end-start)*x/w)),to=Math.min(peaks.length,Math.max(from+1,Math.ceil(start+(end-start)*(x+step)/w)));let peak=0;for(let k=from;k<to;k++)peak=Math.max(peak,peaks[k]||0);const hh=Math.max(1,peak*(h-12));ctx.fillRect(x,(h-hh)/2,1.2,hh);}
}
function node(tag,cls,text){const e=document.createElement(tag);if(cls)e.className=cls;if(text!==undefined)e.textContent=text;return e;}
function renderTimeline(){
 const p=calc(),span=S.info?Math.max(.001,range()):Math.max(1,p.output/24),lane=$("lane"),ruler=$("ruler");
 lane.replaceChildren();ruler.replaceChildren();
 const tickCount=Math.max(2,Math.min(10,Math.ceil($("timeline").clientWidth/135)));
 for(let i=0;i<=tickCount;i++){const t=node("span","tick",seconds(S.start+span*i/tickCount)+"s");t.style.left=(100*i/tickCount)+"%";ruler.append(t);}
 for(const c of p.a){
  const x=c.start/24/span*100,end=c.end/24/span*100;
  if(x>=100)continue;
  const e=node("button","segment"+(c.i===S.selected?" selected":""));e.style.left=Math.max(0,x)+"%";e.style.width=Math.max(0,Math.min(100,end)-Math.max(0,x))+"%";e.style.setProperty("--segment",colors[c.i]);e.type="button";
  e.dataset.sceneType=S.clips[c.i].scene_type;
  e.append(node("b","", "Clip "+(c.i+1)+" · "+sceneLabelJa(S.clips[c.i].scene_type)),node("small","",seconds((c.end-c.start)/24)+"秒"+(S.fit&&c.i===S.count-1?" · 自動":"")));e.title="Clip "+(c.i+1)+" / "+sceneLabel(S.clips[c.i].scene_type)+" / "+transitionLabel(S.clips[c.i].transition)+" / "+seconds(S.start+c.start/24)+"秒";
  e.onclick=()=>selectClip(c.i);lane.append(e);
  if(S.info&&c.i<S.count-1&&end>0&&end<100){const h=node("div","handle");h.style.left=end+"%";h.title="Clip "+(c.i+1)+" の終端をドラッグ";h.onpointerdown=ev=>beginDrag(ev,c.i);lane.append(h);}
 }
 const label=$("planInfo"),largeError=p.maxBoundaryError>1;label.className=p.error||largeError?"error":S.info?"good":"";
 label.textContent=p.error||(!S.info?"楽曲を読み込んでください。":("予定出力 "+p.output+"f / "+seconds(p.output/24)+"秒"+(S.fit?"　末尾カット "+Math.max(0,p.joined-p.target)+"f":"")+(largeError?" ／ 希望の切替位置と最大"+seconds(p.maxBoundaryError)+"秒の差があります。希望尺を確認してください。":"")));
 updatePlayhead();
}
function renderClips(){
 const p=calc();$("clips").replaceChildren();$("clipSummary").textContent=S.count+" clips";
 for(let i=0;i<S.count;i++){
  const c=S.clips[i],t=p.a[i],b=node("button","clip-row"+(i===S.selected?" active":""));b.style.setProperty("--segment",colors[i]);b.type="button";
  const info=node("span","row-info");const heading=node("b","clip-heading","Clip "+(i+1));heading.append(node("span","scene-badge "+c.scene_type,sceneLabelJa(c.scene_type)),node("span","transition-badge "+c.transition,transitionLabel(c.transition)));
  info.append(heading,node("small","",c.references.length+"枚 · "+(c.prompt.trim()?"プロンプト設定済":"未入力")));
  const timing=node("span","timing");timing.append(node("span","",seconds(S.start+t.start/24)+"s"),node("br"),node("span","",seconds(S.start+t.end/24)+"s"));b.append(node("i"),info,timing);b.onclick=()=>selectClip(i);$("clips").append(b);
 }
 renderParts();
}
function volumeValue(v,fallback){
 if(v===null||v===undefined||String(v).trim()==="")return fallback;
 const n=Number(v);return Number.isFinite(n)?Math.max(0,Math.min(100,Math.round(n))):fallback;
}
function renderStoryVolumes(){
 const c=S.clips[S.selected];
 $("storyVolumes").hidden=c.scene_type!=="story_audio";
 $("storyMusicVolume").value=$("storyMusicSlider").value=String(volumeValue(c.story_music_volume,35));
 $("storyAudioVolume").value=$("storyAudioSlider").value=String(volumeValue(c.story_audio_volume,100));
}
function setStoryVolume(field,input){
 const c=S.clips[S.selected];if(c.scene_type!=="story_audio")return;
 const fallback=field==="story_music_volume"?35:100;
 const v=volumeValue(input.value,volumeValue(c[field],fallback));
 if(c[field]!==v){c[field]=v;dirty();}
 renderStoryVolumes();
}
function renderInspector(){
 const c=S.clips[S.selected],t=calc().a[S.selected],last=S.selected===S.count-1,auto=last&&S.fit;
 $("clipTitle").textContent="Clip "+(S.selected+1);
 $("clipTiming").textContent=seconds(S.start+t.start/24)+" – "+seconds(S.start+t.end/24)+" 秒";
 // Show a one-decimal manual target while preserving the exact requested duration
 // from previous projects, auto layout and frame-accurate dragging until edited.
 clipDurationEdited=false;
 $("duration").disabled=auto;$("duration").value=auto?"":String(manualDuration(c.duration));
 const actual=seconds(Math.max(0,t.end-t.start)/24)+" 秒";
 $("durationHint").textContent=auto
   ?"最終Clipは残りの楽曲尺に自動調整します。"+(S.info?" 新規映像 "+actual:"")
   :"自動補正後の新規映像 "+actual+(manualDuration(c.duration)!==c.duration?" ／ 希望尺 "+seconds(c.duration)+" 秒を保持中":"");
 $("storyAudioOption").disabled=false;
 $("sceneType").value=c.scene_type;
 $("sceneTypeHint").textContent=c.scene_type==="story_audio"?"H3でセリフ・効果音を映像と同時生成し、元楽曲に重ねます（検証中：New Shot専用）。このClipの楽曲・生成音声の音量を調整できます。":c.scene_type==="story"
   ?"生成用音声を無音に切り替え、歌唱しない自然な表情の補助指示を追加。完成MVは元楽曲のままです。"
   :"従来の歌唱用音声を使用（Vocal Separation ON＝抽出ボーカル）。完成MVは元楽曲のままです。";
 renderStoryVolumes();
 $("transition").value=c.transition;
 $("transition").disabled=S.selected===0||c.scene_type==="story_audio";
 $("transitionHint").textContent=c.scene_type==="story_audio"?"セリフ・効果音ありはNew Shot固定です。":S.selected===0?"Clip 1は新規ショット固定です。":c.transition==="new_shot"?"前Clipの映像を引き継がず、参照画像とプロンプトで新規生成（22fの重複なし）。":"前ClipのMotion Context 22fを引き継ぎ、動作を継続（出力では重複22fを除去）。";
 $("prompt").value=c.prompt;$("copyPrompt").disabled=$("copyRefs").disabled=S.selected===0;
 $("refCount").textContent=c.references.length+" / 9枚";$("addRef").disabled=c.references.length>=9;
 const grid=$("refs");grid.replaceChildren();
 c.references.forEach((ref,i)=>{
  const card=node("div","ref-card"),img=node("img");img.src=asset(ref);img.alt="Picture "+(i+1);
  const cap=node("div","ref-caption");cap.append(node("b","","Picture "+(i+1)),node("span","name",ref.split("/").pop()));
  const btns=node("div","inline"),prev=node("button","","←"),next=node("button","","→"),del=node("button","","削除");
  prev.disabled=i===0;next.disabled=i===c.references.length-1;
  function shift(j){[c.references[i],c.references[j]]=[c.references[j],c.references[i]];dirty();renderClips();renderInspector();}
  prev.onclick=()=>shift(i-1);next.onclick=()=>shift(i+1);del.onclick=()=>{c.references.splice(i,1);dirty();renderClips();renderInspector();};
  btns.append(prev,next,del);cap.append(btns);card.append(img,cap);grid.append(card);
 });
}
function render(){renderSong();drawWave();renderTimeline();renderClips();renderInspector();}
function selectClip(i){S.selected=Math.max(0,Math.min(i,S.count-1));renderTimeline();renderClips();renderInspector();}
function updatePlayhead(){
 if(!S.info||range()<=0){$("playhead").hidden=true;return;}
 const t=audio.currentTime||0;$("clock").textContent=time(t);let x=(t-S.start)/range();
 $("playhead").hidden=x<0||x>1;$("playhead").style.left=(Math.max(0,Math.min(1,x))*100)+"%";
 $("play").textContent=audio.paused?"▶ 再生":"Ⅱ 一時停止";
}
function seek(t){if(!S.info)return;const v=Math.max(S.start,Math.min(endSec(),t));try{audio.currentTime=v;}catch{}updatePlayhead();}
let drag=null;
function beginDrag(ev,index){ev.preventDefault();ev.stopPropagation();drag={index};}
window.addEventListener("pointermove",ev=>{
 if(!drag||!S.info)return;const rect=$("lane").getBoundingClientRect(),f=Math.max(0,Math.min(1,(ev.clientX-rect.left)/rect.width)),idx=drag.index;
 const prior=S.clips.slice(0,idx).reduce((sum,c)=>sum+c.duration,0);
 const requested=roundEven(f*range()*24)/24-prior;
 S.clips[idx].duration=Math.max(.01,Math.min(15,requested));dirty();renderTimeline();renderClips();renderInspector();
});
window.addEventListener("pointerup",()=>drag=null);window.addEventListener("pointercancel",()=>drag=null);
$("wave").onclick=ev=>{const r=$("wave").getBoundingClientRect();seek(S.start+(ev.clientX-r.left)/r.width*range());};
$("play").onclick=async()=>{if(!S.info)return;if(!audio.paused){audio.pause();return;}if(audio.currentTime<S.start||audio.currentTime>=endSec()-.02)seek(S.start);try{await audio.play();}catch(e){status("ブラウザで試聴できません: "+e.message,true);}};
$("rewind").onclick=()=>seek(S.start);
$("playClip").onclick=async()=>{const t=calc().a[S.selected];seek(S.start+t.start/24);try{await audio.play();}catch(e){status(e.message,true);}};
audio.addEventListener("timeupdate",()=>{if(S.info&&audio.currentTime>=endSec()&&!audio.paused){audio.pause();seek(endSec());}updatePlayhead();});
audio.addEventListener("play",updatePlayhead);audio.addEventListener("pause",updatePlayhead);audio.addEventListener("ended",updatePlayhead);
let raf;function playback(){if(!audio.paused){if(S.info&&audio.currentTime>=endSec()){audio.pause();seek(endSec());}updatePlayhead();}raf=requestAnimationFrame(playback);}raf=requestAnimationFrame(playback);
async function loadSong(path,keepRange=false){
 const token=++S.seq;audio.pause();audio.removeAttribute("src");audio.load();S.audio=path;S.info=null;S.loading=false;if(!path){S.start=0;S.end=null;}render();if(!path){updatePlayhead();return;}
 S.loading=true;status("楽曲の波形を読み込んでいます…");
 try{const d=await api("audio-info?path="+encodeURIComponent(path));if(token!==S.seq)return;S.info=d;audio.src=asset(path);audio.load();if(!keepRange){S.start=0;S.end=null;}if(S.parts.length<=1){if(S.start>=d.duration){S.start=0;S.end=null;}if(S.end!==null&&(S.end>d.duration||S.end<=S.start))S.end=null;}audio.addEventListener("loadedmetadata",()=>seek(S.start),{once:true});render();status("楽曲を読み込みました。");}
 catch(e){if(token===S.seq)status(e.message,true);}finally{if(token===S.seq){S.loading=false;renderParts();}}
}
$("song").onchange=()=>{if(S.parts.length>1)return;dirty();loadSong($("song").value);};
$("start").onchange=()=>{if(!S.info||S.parts.length>1)return;S.start=Math.max(0,Math.min(endSec()-.001,num($("start").value)));dirty();seek(S.start);render();};
$("end").onchange=()=>{
 if(!S.info||S.end===null)return;
 const raw=$("end").value.trim(),v=Number(raw);
 if(!raw||!Number.isFinite(v)||v<=S.start||v>S.info.duration+0.0005){renderSong();status("有効な終了秒を入力してください。",true);return;}
 if(S.parts.length>1){editPartEnd(Math.min(v,S.info.duration));return;}
 S.end=Math.min(S.info.duration,Math.max(S.start+.001,v));dirty();render();
};
$("fullEnd").onchange=()=>{
 if(!S.info||S.activePart<S.parts.length-1){renderSong();return;}
 if(S.parts.length>1&&$("fullEnd").checked&&S.info.samples-roundEven(S.start*S.info.sample_rate)>60*S.info.sample_rate){
  renderSong();status("残りが60秒を超えています。終了秒を指定して次のPartを追加してください。",true);return;
 }
 S.end=$("fullEnd").checked?null:(S.end===null?S.info.duration:S.end);dirty();render();
};
$("fit").onchange=()=>{if(S.parts.length>1){renderSong();return;}S.fit=$("fit").checked;dirty();render();};
for(let i=1;i<=7;i++)$("clipCount").add(new Option(i,i));
$("clipCount").onchange=()=>{S.count=Number($("clipCount").value);S.selected=Math.min(S.selected,S.count-1);dirty();render();};
function split(recommend){if(!S.info||range()<=0){status("先に楽曲を選択してください。",true);return;}if(recommend)S.count=Math.max(1,Math.min(7,Math.ceil(range()/13.5)));S.selected=Math.min(S.selected,S.count-1);const each=Math.min(15,range()/S.count);for(let i=0;i<S.count;i++)S.clips[i].duration=Math.max(.01,each);dirty();render();const p=calc();status(p.error||"均等配置しました。各Clipの境界を調整できます。",!!p.error);}
$("split").onclick=()=>split(false);$("recommend").onclick=()=>split(true);
// The correction uses exactly the same legal lengths as calcRaw() and the
// Python project reader. It never changes requested durations.
function durationForGenerated(g,i){
 const d=Math.min(15,(g-contextFrames(i))/24);
 return d>0&&generate(d,i)===g?d:null;
}
function correctionChoices(i,original){
 const prefix=contextFrames(i),g0=generate(original,i),max=generate(15,i);
 // Avoid creating very short new shots unless the current clip is already
 // that short. Continue must always leave fresh frames after its 22f prefix.
 const min=prefix?39:Math.min(22,g0);
 const nextContinues=i+1<S.count&&contextFrames(i+1)>0;
 const choices=[];
 for(let g=min;g<=max;g+=17){
  if(g<=prefix||(nextContinues&&g<22))continue;
  const duration=durationForGenerated(g,i);
  if(duration!==null)choices.push({g,fresh:g-prefix,duration});
 }
 return choices;
}
function planDurationCorrection(before,original){
 if(!S.info||!Number.isSafeInteger(before.target)||before.target<1||S.start<0||endSec()>S.info.duration+1e-7)
  return {error:"先に楽曲と生成範囲を設定してください。"};
 if(original.some(d=>!Number.isFinite(d)||d<=0||d>15))
  return {error:"各ClipのDurationを確認してください（0より大きく15秒以下）。"};
 const count=S.fit?S.count-1:S.count,target=before.target;
 if(count===0)return before.error?{error:before.error}:{durations:original,after:before,afterError:0};
 const wanted=[];let sum=0;
 for(let i=0;i<count;i++){sum+=original[i]*24;wanted.push(sum);}
 const maxError=plan=>Math.max(0,...wanted.map((t,i)=>Math.abs(plan.a[i].end-t)))/24;
 // A pre-aligned requested plan is already optimal without any search.
 if(!before.error&&maxError(before)<1e-9)return {durations:original,after:before,afterError:0};
 // Dynamic programming: minimize the sum of squared errors at cumulative
 // boundaries. With the next-Continue constraint enforced in each choice,
 // only the cumulative fresh frame count is needed as the state key.
 let states=new Map([[0,{score:0,moves:0,durations:[]}]]);
 for(let i=0;i<count;i++){
  const choices=correctionChoices(i,original[i]),next=new Map();
  for(const [cursor,state] of states){
   const prefix=contextFrames(i);
   if(prefix&&cursor<prefix)continue;
   for(const choice of choices){
    const end=cursor+choice.fresh;
    if(end>target-(S.fit?1:0))continue;
    const error=end-wanted[i],score=state.score+error*error;
    const moves=state.moves+Math.abs(choice.g-before.a[i].generated);
    const prev=next.get(end);
    if(!prev||score<prev.score-1e-8||(Math.abs(score-prev.score)<=1e-8&&moves<prev.moves))
     next.set(end,{score,moves,durations:[...state.durations,choice.duration]});
   }
  }
  states=next;if(!states.size)break;
 }
 let best=null;
 for(const [cursor,state] of states){
  if(S.fit){
   const i=S.count-1,prefix=contextFrames(i),remaining=target-cursor;
   if(remaining<=0||(prefix&&cursor<prefix))continue;
   const g=5+17*Math.max(0,Math.ceil((remaining+prefix-5)/17));
   if(g>generate(15,i)||g<=prefix)continue;
  }
  if(!best||state.score<best.score-1e-8||(Math.abs(state.score-best.score)<=1e-8&&state.moves<best.moves))
   best=state;
 }
 if(!best)return {error:"現在のClip数・接続設定では補正できません。楽曲範囲またはClip数を調整してください。"};
 const durations=best.durations.concat(S.fit?[original[S.count-1]]:[]);
 const after=calcRaw(durations);
 if(after.error)return {error:"補正できませんでした："+after.error};
 // When the legal frame plan already matches, keep the original durations.
 if(!before.error&&after.a.every((c,i)=>c.generated===before.a[i].generated))
  return {durations:original,after:before,afterError:maxError(before)};
 return {durations,after,afterError:maxError(after)};
}
function commitManualDuration(){
 const field=$("duration");
 clipDurationEdited=false;
 if(field.disabled)return;
 const raw=String(field.value).trim(),value=Number(raw);
 if(!raw||!Number.isFinite(value)){renderInspector();return;}
 const c=S.clips[S.selected],next=manualDuration(value);
 if(c.duration===next){field.value=String(next);return;}
 c.duration=next;dirty();renderTimeline();renderClips();renderInspector();
}
$("duration").oninput=()=>{clipDurationEdited=true;};
$("duration").onchange=commitManualDuration;
$("duration").onkeydown=e=>{if(e.key==="Enter"){e.preventDefault();if(clipDurationEdited)commitManualDuration();}};
// Also commit when the user explicitly retypes the displayed duration even if
// its displayed value did not change (e.g. replacing a retained 7.083s with 7.1s).
$("duration").onblur=()=>{if(clipDurationEdited)commitManualDuration();};
$("sceneType").onchange=()=>{const c=S.clips[S.selected],type=$("sceneType").value;c.scene_type=type;if(type==="story_audio")c.transition="new_shot";dirty();renderTimeline();renderClips();renderInspector();};
$("storyMusicSlider").oninput=()=>$("storyMusicVolume").value=$("storyMusicSlider").value;
$("storyAudioSlider").oninput=()=>$("storyAudioVolume").value=$("storyAudioSlider").value;
$("storyMusicSlider").onchange=()=>setStoryVolume("story_music_volume",$("storyMusicSlider"));
$("storyAudioSlider").onchange=()=>setStoryVolume("story_audio_volume",$("storyAudioSlider"));
$("storyMusicVolume").onchange=()=>setStoryVolume("story_music_volume",$("storyMusicVolume"));
$("storyAudioVolume").onchange=()=>setStoryVolume("story_audio_volume",$("storyAudioVolume"));
$("storyVolumeReset").onclick=()=>{
 const c=S.clips[S.selected];if(c.scene_type!=="story_audio")return;
 c.story_music_volume=35;c.story_audio_volume=100;dirty();renderStoryVolumes();
};
$("transition").onchange=()=>{if(S.selected===0||S.clips[S.selected].scene_type==="story_audio")return;S.clips[S.selected].transition=$("transition").value;dirty();renderTimeline();renderClips();renderInspector();};
$("prompt").oninput=()=>{S.clips[S.selected].prompt=$("prompt").value;dirty();renderClips();};
$("copyPrompt").onclick=()=>{if(S.selected>0){S.clips[S.selected].prompt=S.clips[S.selected-1].prompt;dirty();renderClips();renderInspector();}};
$("copyRefs").onclick=()=>{if(S.selected>0){S.clips[S.selected].references=[...S.clips[S.selected-1].references];dirty();renderClips();renderInspector();}};
function addRef(path,index=S.selected){if(!path)return;const c=S.clips[index];if(c.references.length>=9){status("参照画像は最大9枚です。",true);return;}c.references.push(path);dirty();renderClips();renderInspector();}
$("addRef").onclick=()=>addRef($("imagePicker").value);
// Image uploads are independent of existing audio/project operations.
let imageUploadBusy=false;
async function sendImage(file,choice=null){
 const form=new FormData();form.append("file",file);
 const query=choice?"?"+new URLSearchParams(choice).toString():"";
 const response=await fetch(BASE+"/api/upload"+query,{method:"POST",body:form});
 const data=await response.json();
 if(response.status===409&&data.conflict)return data;
 if(!response.ok)throw new Error(data.error||response.statusText);
 return data;
}
function resolveImageConflict(file,conflict){
 const dialog=$("imageConflict"),input=$("renameImage"),error=$("imageConflictError");
 const newURL=URL.createObjectURL(file);
 let current=conflict;
 return new Promise((resolve,reject)=>{
  let busy=false,settled=false;
  const buttons=[$("imageConflictCancel"),$("imageConflictOverwrite"),$("imageConflictRename")];
  function setBusy(value){busy=value;input.disabled=value;buttons.forEach(b=>b.disabled=value);}
  function showError(message){error.textContent=message;error.hidden=!message;}
  function display(next){
   current=next;
   $("imageConflictMessage").textContent=next.changed?"確認後に元画像が変更されました。もう一度比較してください。":"既存画像とアップロードする画像の内容が異なります。";
   $("existingImagePreview").src=asset(next.path)+"&preview="+Date.now();
   $("existingImageName").textContent=next.name;
   $("incomingImagePreview").src=newURL;
   $("incomingImageName").textContent=file.name;
   input.value=next.suggested_name;
   showError("");
  }
  function finish(result,exception=null){
   if(settled)return;
   settled=true;
   dialog.removeEventListener("cancel",cancel);
   dialog.removeEventListener("keydown",key);
   dialog.removeEventListener("close",closed);
   buttons.forEach(b=>b.onclick=null);
   $("existingImagePreview").removeAttribute("src");
   $("incomingImagePreview").removeAttribute("src");
   URL.revokeObjectURL(newURL);
   setBusy(false);
   if(dialog.open)dialog.close();
   if(exception)reject(exception);else resolve(result);
  }
  function cancel(event){event.preventDefault();if(!busy)finish(null);}
  function closed(){if(!settled)finish(null);}
  function key(event){if(event.key==="Enter"&&event.target===input&&!busy&&!event.isComposing){event.preventDefault();rename();}}
  async function submit(choice){
   if(busy)return;
   setBusy(true);showError("");
   try{
    const result=await sendImage(file,choice);
    if(result.conflict){display(result.conflict);setBusy(false);input.focus();input.select();}
    else finish(result);
   }catch(e){showError(e.message);setBusy(false);}
  }
  function rename(){
   const name=input.value.trim();
   if(!name){showError("保存するファイル名を入力してください。");input.focus();return;}
   if(name.toLowerCase()===current.name.toLowerCase()){showError("元画像と異なるファイル名を入力してください。");input.focus();return;}
   submit({action:"rename",name});
  }
  $("imageConflictCancel").onclick=()=>{if(!busy)finish(null);};
  $("imageConflictRename").onclick=rename;
  $("imageConflictOverwrite").onclick=()=>{
   if(busy)return;
   if(!confirm("「"+current.name+"」を新しい画像で上書きしますか？\nこの画像を参照するすべてのプロジェクトに影響します。生成中の素材は上書きしないでください。"))return;
   submit({action:"overwrite",name:current.name,expected:current.sha256});
  };
  dialog.addEventListener("cancel",cancel);
  dialog.addEventListener("keydown",key);
  dialog.addEventListener("close",closed);
  try{display(current);dialog.showModal();input.focus();input.select();}catch(e){finish(null,e);}
 });
}
async function uploadImage(file){
 if(!file||imageUploadBusy)return;
 const index=S.selected,partIndex=S.activePart,projectName=S.loadedName,clip=S.clips[index];
 if(clip.references.length>=9){status("参照画像は最大9枚です。",true);return;}
 imageUploadBusy=true;$("imageUpload").disabled=true;status("画像を確認しています…");
 try{
  let result=await sendImage(file);
  if(result.conflict)result=await resolveImageConflict(file,result.conflict);
  if(!result){status("画像のアップロードをキャンセルしました。");return;}
  if(result.result==="overwritten")assetVersions.set(result.path,Date.now());
  const message=result.result==="reused"?"同一画像が登録済みのため、既存画像を使用しました。":result.result==="overwritten"?"画像を上書き保存しました。":"画像を追加しました。";
  // A successful disk write is not undone by a failed inventory refresh.
  try{await refresh();}catch(e){status("画像は保存済みですが、素材一覧の更新に失敗しました： "+e.message,true);return;}
  if(S.activePart===partIndex&&S.loadedName===projectName&&S.clips[index]===clip&&index<S.count){
   if(clip.references.includes(result.path)){renderInspector();status(message+" このClipには設定済みです。");}
   else if(clip.references.length>=9){renderInspector();status("画像は素材一覧にあります。参照画像は最大9枚です。",true);}
   else{addRef(result.path,index);status(message);}
  }else{
   renderInspector();status("画像を保存・確認しました。素材一覧から選択してください。");
  }
 }catch(e){status(e.message,true);}
 finally{imageUploadBusy=false;$("imageUpload").disabled=false;}
}
async function uploadAudio(file){if(!file)return;const form=new FormData();form.append("file",file);status("アップロード中…");try{const r=await api("upload",{method:"POST",body:form});await refresh();$("song").value=r.path;dirty();await loadSong(r.path);}catch(e){status(e.message,true);}}
$("songUpload").onchange=e=>{if(S.parts.length>1)return;uploadAudio(e.target.files[0]);e.target.value="";};
$("imageUpload").onchange=e=>{uploadImage(e.target.files[0]);e.target.value="";};
$("refresh").onclick=async()=>{try{await refresh();status("素材一覧を更新しました。");}catch(e){status(e.message,true);}};
function discard(){return !S.dirty||confirm("未保存の変更を破棄しますか？");}
function setClips(clips){S.clips=Array.from({length:7},(_,i)=>clips[i]?{duration:clips[i].requested_duration??clips[i].duration,prompt:clips[i].prompt,references:[...clips[i].references],scene_type:["story","story_audio"].includes(clips[i].scene_type)?clips[i].scene_type:"performance",story_music_volume:volumeValue(clips[i].story_music_volume,35),story_audio_volume:volumeValue(clips[i].story_audio_volume,100),transition:i===0||clips[i].scene_type==="story_audio"?"new_shot":clips[i].transition==="new_shot"?"new_shot":"continue"}:emptyClip(i));S.count=clips.length;S.selected=0;}
function cloneClip(c){return {...c,references:[...c.references]};}
function snapshotActive(){
 const p=calc();
 const clips=S.clips.slice(0,S.count).map((c,i)=>{
  const clip=cloneClip(c);
  clip.requested_duration=c.duration;clip.duration=p.durations[i];
  return clip;
 });
 return {start_seconds:S.start,end_seconds:S.end,final_fit:S.fit,clips};
}
function stashPart(){S.parts[S.activePart]=snapshotActive();}
function applyPart(index){
 const part=S.parts[index];if(!part)return;
 S.activePart=index;S.start=part.start_seconds;S.end=part.end_seconds;S.fit=part.final_fit;
 setClips(part.clips);
}
function partEnd(part){return part.end_seconds??S.info?.duration;}
function completePart(part){return part.clips.every(c=>c.prompt.trim()&&c.references.length);}
function partRange(part){const end=partEnd(part);return seconds(part.start_seconds)+"–"+(end===undefined?"曲末":seconds(end)+"s");}
function renderParts(){
 stashPart();
 const multi=S.parts.length>1, count=S.parts.length, sel=$("partSelect");
 sel.replaceChildren();
 S.parts.forEach((part,i)=>sel.add(new Option("Part "+String(i+1).padStart(3,"0")+" | "+partRange(part)+" | "+part.clips.length+" Clip"+(completePart(part)?"":" · 未設定"),String(i))));
 sel.value=String(S.activePart);
 $("partsInfo").textContent=count+" Part · 全体 "+seconds(S.parts[0].start_seconds)+"–"+(partEnd(S.parts[count-1])===undefined?"曲末":seconds(partEnd(S.parts[count-1]))+"秒");
 const last=S.activePart===count-1;
 const canAppend=!!S.info&&!S.loading&&last&&S.end!==null&&roundEven(S.end*S.info.sample_rate)<S.info.samples&&count<64;
 $("addPart").disabled=!canAppend;
 $("resetParts").disabled=!multi;
 $("copyPart").disabled=S.activePart===0;
 $("partHint").textContent=!S.info
   ?"楽曲を選択し、終了秒を指定して次のPartを追加できます。"
   :!last?"このPartの終了秒を変更すると、次のPartの開始秒も連動します。Partを追加する場合は最終Partを選択してください。"
   :count>=64?"最大64 Partです。"
   :"「曲末まで」をOFFにし、楽曲先頭からの終了秒を指定して「次のPartを追加」を押します。次の開始秒は自動設定されます（複数Partでは各Part最大60秒・境界は24fpsに補正）。";
 const name=$("projectName").value.trim();
 $("partOutput").textContent=/^[A-Za-z0-9_-]{1,64}$/.test(name)
   ?"video/MiniMax_H3_MusicVideo/"+name+"/Part_"+String(S.activePart+1).padStart(3,"0")+"_…"
   :"プロジェクト名を入力してください";
 refreshMergeControls();
}
function clipsForRange(length,source=[]){
 const needed=Math.max(1,Math.ceil(length/13.5)),cap=Math.max(1,Math.min(7,Math.floor(length/1.5)));
 const n=Math.min(7,Math.max(needed,Math.min(source.length,cap)));
 const clips=Array.from({length:n},(_,i)=>{
  const clip=cloneClip(source[i]||emptyClip(i));
  delete clip.requested_duration;
  return {...clip,duration:Math.max(.01,Math.min(15,length/n)),transition:i===0?"new_shot":(source[i]?.transition==="new_shot"?"new_shot":"continue")};
 });
 // Start with legal lengths rounded down, then top up preceding clips only if
 // necessary to fit the remaining frames inside the last clip's legal maximum.
 const target=Math.max(1,Math.ceil(length*24-1e-8)),fresh=[],maxima=[];
 let cursor=0;
 for(let i=0;i<n;i++){
  const prefix=clips[i].transition==="continue"?22:0;
  const nextContinues=i+1<n&&clips[i+1].transition==="continue";
  const minGen=prefix?39:nextContinues?22:5;
  const maxGen=prefix?5+17*roundEven((360+prefix-5)/17):360+(5-360%17+17)%17;
  const g=Math.max(minGen,Math.min(maxGen,5+17*Math.floor((target/n+prefix-5)/17)));
  fresh.push(g-prefix);maxima.push(maxGen-prefix);
  if(i<n-1)cursor+=g-prefix;
 }
 while(target-cursor>maxima[n-1]){
  const i=fresh.findIndex((f,j)=>j<n-1&&f+17<=maxima[j]&&cursor+17<target);
  if(i<0)break;fresh[i]+=17;cursor+=17;
 }
 for(let i=0;i<n-1;i++)clips[i].duration=Math.max(.01,Math.min(15,fresh[i]/24));
 return clips;
}
$("partSelect").onchange=()=>{
 const index=Number($("partSelect").value);if(index===S.activePart||!S.parts[index])return;
 audio.pause();stashPart();applyPart(index);dirty();seek(S.start);render();
 status("Part "+(index+1)+" に切り替えました。生成するには保存してください。");
};
// A non-final Part must end at an exact 24fps frame AND audio sample
// boundary, measured from its own start. Use integers to avoid cumulative
// floating-point or audio/video drift (e.g. 44100Hz needs a two-frame grid).
function gcd(a,b){while(b){const t=a%b;a=b;b=t;}return a;}
function boundarySample(start,desired,limit){
 const sr=S.info.sample_rate,q=sr/gcd(sr,24);
 const maxUnits=Math.floor((Math.min(limit,start+60*sr)-start)/q);
 if(maxUnits<1)throw new Error("次のPartのための有効な分割位置がありません。終了秒を調整してください。");
 if(desired<=start||desired>limit||desired-start>60*sr)throw new Error("終了秒を確認してください（1 Part最大60秒、次Partと重複不可）。");
 const units=Math.min(maxUnits,Math.max(1,roundEven((desired-start)/q)));
 return start+units*q;
}
function editPartEnd(value){
 const sr=S.info.sample_rate,total=S.info.samples,a=roundEven(S.start*sr),desired=roundEven(value*sr);
 const index=S.activePart,last=index===S.parts.length-1;
 try{
  if(desired<=a||desired>total||desired-a>60*sr)throw new Error("終了秒を確認してください（1 Part最大60秒）。");
  if(last){
   S.end=desired/sr;audio.pause();dirty();render();
   const error=calc().error;status(error||"終了秒を変更しました。",!!error);return;
  }
  const next=S.parts[index+1],nextEnd=next.end_seconds===null?total:roundEven(next.end_seconds*sr);
  const boundary=boundarySample(a,desired,nextEnd-1);
  if(nextEnd-boundary>60*sr)throw new Error("次のPartが60秒を超えます。先に次のPartの終了秒を調整してください。");
  if(boundary===roundEven(S.end*sr)){renderSong();return;}
  audio.pause();S.end=boundary/sr;stashPart();const selected=S.selected,firstError=calc().error;
  next.start_seconds=S.end;applyPart(index+1);const nextError=calc().error;stashPart();
  applyPart(index);S.selected=selected;dirty();seek(S.start);render();
  const error=firstError||nextError;
  status("境界を "+seconds(boundary/sr)+" 秒に変更しました。次Partの開始秒も更新しました。"+(error?" Clip尺を確認してください："+error:""),!!error);
 }catch(e){renderSong();status(e.message,true);}
}
$("addPart").onclick=()=>{
 const sr=S.info?.sample_rate,total=S.info?.samples;
 if(!sr||S.loading||S.activePart!==S.parts.length-1||S.parts.length>=64||S.end===null)return;
 try{
  const a=roundEven(S.start*sr),desired=roundEven(S.end*sr);
  const boundary=boundarySample(a,desired,total-1);
  const nextEnd=Math.min(total,boundary+60*sr);
  audio.pause();S.end=boundary/sr;S.fit=true;stashPart();const previousError=calc().error;
  const clips=clipsForRange((nextEnd-boundary)/sr);
  for(const clip of clips)clip.requested_duration=clip.duration;
  S.parts.push({start_seconds:boundary/sr,end_seconds:nextEnd===total?null:nextEnd/sr,final_fit:true,clips});
  applyPart(S.parts.length-1);dirty();seek(S.start);render();
  const error=calc().error||previousError;
  status("Part "+(S.activePart+1)+" を追加しました。開始 "+seconds(S.start)+" 秒。"+(error?" Clip尺を確認してください："+error:" 終了秒とシーンを設定してください。"),!!error);
 }catch(e){status(e.message,true);}
};
$("resetParts").onclick=()=>{
 if(S.parts.length<=1||!confirm("1 Partに戻すと、現在のPart以外のシーン設定は削除されます。続けますか？"))return;
 audio.pause();stashPart();const current=snapshotActive(),first=S.parts[0],last=S.parts[S.parts.length-1];
 S.parts=[{...current,start_seconds:first.start_seconds,end_seconds:last.end_seconds}];applyPart(0);dirty();seek(S.start);render();
 status("1 Partに戻しました。長い楽曲は再分割するか楽曲範囲を調整してください。");
};
$("copyPart").onclick=()=>{
 if(S.activePart===0||!S.info||!confirm("現在のPartのClip設定を前Partの設定で置き換え、尺を均等配置しますか？"))return;
 setClips(clipsForRange(range(),S.parts[S.activePart-1].clips));
 dirty();render();status("前Partのシーン設定をコピーしました。");
};
$("newProject").onclick=async()=>{
 const button=$("newProject");
 if(button.disabled||projectLoadBusy)return;
 let name=$("projectName").value.trim();
 // When an existing project is still displayed, ask for the new name before
 // changing anything. A manually entered new name retains the one-click flow.
 if(!name||(S.loadedName&&name.toLowerCase()===S.loadedName.toLowerCase())){
  const proposed=window.prompt("新規プロジェクト名を確認してください。",nextProjectName());
  if(proposed===null){status("新規プロジェクトの登録をキャンセルしました。");return;}
  name=String(proposed).trim();
 }
 if(!/^[A-Za-z0-9_-]{1,64}$/.test(name)){status("新規プロジェクト名を英数字・_・-で入力してください。",true);return;}
 if(S.files.projects.some(n=>n.toLowerCase()===name.toLowerCase())){status("同名プロジェクトが存在します。別の名前を入力してください（候補："+nextProjectName()+"）。",true);return;}
 if(S.dirty&&(S.loadedName||S.audio||S.clips.some(c=>c.prompt.trim()||c.references.length))&&!confirm("現在の未保存の編集内容を破棄して、"+name+" を新規登録しますか？"))return;
 const main=document.querySelector("main"),header=document.querySelector("header");
 button.disabled=true;main.inert=true;header.inert=true;
 const project={version:2,generation_mode:"REF2VA",audio:"",active_part:1,parts:[{start_seconds:0,end_seconds:null,final_fit:true,clips:Array.from({length:3},(_,i)=>({...emptyClip(i),requested_duration:5}))}]};
 try{
  status("新規プロジェクトを登録しています…");
  const r=await api("project",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({name,revision:null,project})});
  audio.pause();S.seq++;S.loading=false;audio.removeAttribute("src");audio.load();
  S.loadedName=name;S.revision=r.revision;S.path=r.path;S.audio="";S.info=null;
  S.parts=r.project.parts;applyPart(0);$("song").value="";$("projectName").value=name;
  $("clock").textContent=time(0);updatePlayhead();
  if(!S.files.projects.includes(name))S.files.projects.push(name);
  fill($("projectList"),S.files.projects,"プロジェクトを選択",name);
  clean();render();rememberProject(name);
  try{await refresh();}catch(e){status("新規登録済み。素材一覧の更新に失敗しました："+e.message,true);return;}
  status("新規プロジェクトを登録しました："+name+"。Master Songを選択してください。");
 }catch(e){status("新規登録できませんでした："+e.message,true);}
 finally{button.disabled=false;main.inert=false;header.inert=false;}
};
$("projectName").oninput=()=>{dirty();renderParts();};
// Retrieve both project and audio metadata before changing the current editor.
// A missing project or missing/unreadable audio must not replace the draft.
let projectLoadBusy=false;
async function loadProject(name,automatic=false){
 if(!name||projectLoadBusy)return;
 projectLoadBusy=true;
 const main=document.querySelector("main"),header=document.querySelector("header");
 main.inert=true;header.inert=true;
 status(automatic?"前回のプロジェクトを読み込んでいます…":"プロジェクトを読み込んでいます…");
 try{
  const r=await api("project?name="+encodeURIComponent(name)),d=r.project;
  const info=d.audio?await api("audio-info?path="+encodeURIComponent(d.audio)):null;
  audio.pause();S.seq++;S.loading=false;audio.removeAttribute("src");audio.load();
  S.loadedName=name;S.revision=r.revision;S.path=r.path;
  $("projectName").value=name;$("projectList").value=name;
  S.audio=d.audio;S.info=info;S.parts=d.parts;applyPart(d.active_part-1);
  // Match the existing loadSong(..., true) range normalization for single Parts.
  if(info&&S.parts.length<=1){if(S.start>=info.duration){S.start=0;S.end=null;}if(S.end!==null&&(S.end>info.duration||S.end<=S.start))S.end=null;}
  fill($("song"),S.files.audio,"楽曲を選択",S.audio);
  if(S.audio&&S.info){audio.addEventListener("loadedmetadata",()=>seek(S.start),{once:true});audio.src=asset(S.audio);audio.load();seek(S.start);}
  else{$("clock").textContent=time(0);updatePlayhead();}
  const savedPlan=calcRaw(d.parts[S.activePart].clips.map(c=>c.duration)),preview=calc();
  const recalculated=S.info&&(preview.error!==savedPlan.error||preview.output!==savedPlan.output||preview.a.some((c,i)=>c.generated!==savedPlan.a[i].generated||c.start!==savedPlan.a[i].start||c.end!==savedPlan.a[i].end));
  clean();if(recalculated)dirty();render();rememberProject(name);
  status((automatic?"保存済みプロジェクトを自動読込しました： ":"プロジェクトを読み込みました： ")+name+" ／ Part "+(S.activePart+1)+(recalculated?" ／ 尺を再計算しました。確認して保存してください。":""));
 }catch(e){
  status((automatic?"自動読込できませんでした。保存済みプロジェクトを選択して読み込んでください： ":"プロジェクトを読み込めませんでした： ")+e.message,true);
 }finally{projectLoadBusy=false;main.inert=false;header.inert=false;}
}
$("load").onclick=()=>{const name=$("projectList").value;if(!name||projectLoadBusy||!discard())return;loadProject(name);};

// Portable backup: original project schema plus optional name. Export the
// entire editor state (including inactive Parts and unsaved edits).
function settingsSnapshot(){
 stashPart();
 return {version:2,generation_mode:"REF2VA",project_name:$("projectName").value.trim(),
         audio:S.audio,active_part:S.activePart+1,parts:S.parts};
}
function backupTimestamp(date=new Date()){
 const pad=n=>String(n).padStart(2,"0");
 return String(date.getFullYear())+pad(date.getMonth()+1)+pad(date.getDate())+
        "_"+pad(date.getHours())+pad(date.getMinutes())+pad(date.getSeconds());
}
function backupFilename(raw){
 let name=String(raw).trim();
 if(!name||/[<>:"/\\|?*\x00-\x1f]/.test(name)||/[. ]$/.test(name))
  throw new Error("有効なファイル名を入力してください（パスは指定できません）。");
 if(!/\.json$/i.test(name))name+=".json";
 if(name.length>240||/^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)/i.test(name))
  throw new Error("使用できないファイル名です。");
 return name;
}
$("exportSettings").onclick=async()=>{
 const button=$("exportSettings");
 if(button.disabled)return;
 button.disabled=true;
 try{
  const name=$("projectName").value.trim();
  if(!/^[A-Za-z0-9_-]{1,64}$/.test(name))throw new Error("プロジェクト名は英数字・_・-を使ってください。");
  if(S.loading||(S.audio&&!S.info))throw new Error("楽曲の読み込みを完了してください。");
  const blob=new Blob([JSON.stringify(settingsSnapshot(),null,2)+"\n"],{type:"application/json;charset=utf-8"});
  if(blob.size>2000000)throw new Error("MV設定JSONが大きすぎます（2MBまで）。");
  const suggested=name+"_mv_settings_"+backupTimestamp()+".json";
  // Prefer the browser's native Save As picker, when available. Call from
  // the actual button click before any awaits that might lose activation.
  let handle=null;
  if(typeof window.showSaveFilePicker==="function"){
   try{
    handle=await window.showSaveFilePicker({
     suggestedName:suggested,
     types:[{description:"MV設定ファイル（JSON）",accept:{"application/json":[".json"]}}],
     excludeAcceptAllOption:true
    });
   }catch(e){
    if(e.name==="AbortError"){status("JSON設定の保存をキャンセルしました。");return;}
    if(e.name!=="SecurityError"&&e.name!=="NotSupportedError")throw e;
   }
  }
  if(handle){
   let writer=null;
   try{
    writer=await handle.createWritable();
    await writer.write(blob);
    await writer.close();
    writer=null;
   }catch(e){
    if(writer){try{await writer.abort();}catch{}}
    throw e;
   }
   status("全PartのMV設定を保存しました： "+handle.name);
   return;
  }
  // Fallback: customizable filename even if native picker is unavailable.
  const raw=window.prompt("MV設定JSONの保存ファイル名を指定してください。",suggested);
  if(raw===null){status("JSON設定の保存をキャンセルしました。");return;}
  const filename=backupFilename(raw);
  const url=URL.createObjectURL(blob),a=document.createElement("a");
  a.href=url;a.download=filename;document.body.append(a);a.click();a.remove();
  setTimeout(()=>URL.revokeObjectURL(url),1000);
  status("JSONのダウンロードを開始しました： "+filename+" ／ 保存先はブラウザの設定に従います。");
 }catch(e){status("MV設定の保存に失敗しました： "+e.message,true);}
 finally{button.disabled=false;}
};
let importingSettings=false;
$("importSettings").onclick=()=>{if(!importingSettings)$("settingsFile").click();};
async function restoreSettings(file){
 if(!file||importingSettings)return;
 importingSettings=true;$("importSettings").disabled=true;
 try{
  if(file.size>2000000)throw new Error("MV設定JSONが大きすぎます（2MBまで）。");
  status("MV設定JSONを確認しています…");
  const raw=await file.text();
  const r=await api("settings-import",{method:"POST",headers:{"Content-Type":"application/json"},body:raw});
  const same=!!(S.loadedName&&S.revision&&r.project_name===S.loadedName&&$("projectName").value.trim()===S.loadedName);
  const name=same?S.loadedName:r.suggested_name;
  const message=same
   ?"現在のプロジェクトの編集内容をJSONで置き換えます。プロジェクト保存を押すまでは既存の保存済み設定を変更しません。続けますか？"
   :"JSON設定を「"+name+"」という新しい下書きとして読み込みます。現在の編集内容は置き換わりますが、既存の保存済みプロジェクトは変更しません。続けますか？";
  if(!confirm(message)){status("JSON設定の読み込みをキャンセルしました。");return;}
  const d=r.project;
  audio.pause();S.seq++;S.loading=false;audio.removeAttribute("src");audio.load();
  if(!same){S.loadedName=null;S.revision=null;S.path="";$("path").value="";}
  $("projectName").value=name;S.audio=d.audio;S.info=r.audio_info;
  S.parts=d.parts;applyPart(d.active_part-1);
  fill($("song"),S.files.audio,"楽曲を選択",S.audio);
  if(S.audio&&S.info){audio.addEventListener("loadedmetadata",()=>seek(S.start),{once:true});audio.src=asset(S.audio);audio.load();seek(S.start);}
  else{$("clock").textContent=time(0);updatePlayhead();}
  dirty();render();
  status(r.warning?"JSON設定を読み込みました。生成前に設定を完了してください： "+r.warning:"JSON設定を読み込みました。右上のプロジェクト保存で確定してください。",!!r.warning);
 }catch(e){status("MV設定の読み込みに失敗しました： "+e.message,true);}
 finally{importingSettings=false;$("importSettings").disabled=false;}
}
$("settingsFile").onchange=e=>{const file=e.target.files?.[0];e.target.value="";if(file)restoreSettings(file);};
$("save").onclick=async()=>{
 try{
  const name=$("projectName").value.trim();
  if(!/^[A-Za-z0-9_-]{1,64}$/.test(name))throw new Error("プロジェクト名は英数字・_・-を使ってください。");
  if(S.loading||(S.audio&&!S.info))throw new Error("楽曲の読み込みを完了してください。");
  stashPart();const project={version:2,generation_mode:"REF2VA",audio:S.audio,active_part:S.activePart+1,parts:S.parts};
  $("save").disabled=true;status("プロジェクトを保存しています…");
  const r=await api("project",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({name,revision:name===S.loadedName?S.revision:null,project})});
  S.loadedName=name;S.path=r.path;S.revision=r.revision;clean();rememberProject(name);await refresh();render();status(r.warning?"下書きを保存しました。生成前に設定を完了してください："+r.warning:activeReady()?"保存しました。Part "+(S.activePart+1)+" を生成できます。":"下書きを保存しました。生成前に選択Partのプロンプト・参照画像を設定してください。");
 }catch(e){status(e.message,true);}finally{$("save").disabled=false;}
};
$("copyPath").onclick=async()=>{try{if(navigator.clipboard)await navigator.clipboard.writeText(S.path);else{$("path").select();document.execCommand("copy");}status("パスをコピーしました。");}catch(e){$("path").select();status("パスを選択しました。Ctrl+Cでコピーしてください。");}};
function mergeReady(){return !!(S.loadedName&&S.revision&&S.info&&!S.dirty&&!S.loading&&S.parts.length>1&&$("projectName").value.trim()===S.loadedName);}
function mergeCurrent(){return !!(mergeReady()&&M.data&&M.name===S.loadedName&&M.revision===S.revision);}
function mergeMessage(text="",bad=false){$("mergeStatus").textContent=text;$("mergeStatus").className=bad?"error":"good";}
function refreshMergeControls(){
 const ready=mergeReady(),same=mergeCurrent();
 if(!same&&M.data){
  M.data=null;M.name=null;M.revision=null;M.selections=[];$("mergeRows").replaceChildren();
  $("mergeSummary").textContent="";
 }
 $("mergeScan").disabled=!ready||M.busy;
 $("mergeRun").disabled=!same||M.busy||M.selections.length!==M.data?.parts.length||M.selections.some(x=>!x);
 $("mergeHint").textContent=!ready?"2 Part以上のプロジェクトを保存してから結合できます。":M.busy?"処理中です。完了まで待ってください。":"すべてのPartの生成完了後に動画を取得し、使用するファイルを選択してください。映像は再エンコードせず、セリフ・効果音ありのPartは完成音声、その他は元楽曲を使用します。";
}
function paintMergeRows(){
 const list=$("mergeRows");list.replaceChildren();
 if(!M.data)return;
 M.data.parts.forEach((part,i)=>{
  const row=node("div","merge-row"),label=node("label","", "Part "+String(part.index).padStart(3,"0")+" | "+seconds(part.start)+"–"+seconds(part.end)+"s · "+part.frames+"f · "+(part.audio_source==="part_mix"?"完成音声":"元楽曲"));
  const select=node("select");select.id="mergePart"+part.index;label.htmlFor=select.id;
  select.add(new Option(part.files.length?"結合する動画を選択":"動画が見つかりません",""));
  part.files.forEach(f=>select.add(new Option(f.name+" · "+(f.bytes/1048576).toFixed(1)+" MB",f.name)));
  select.value=M.selections[i]||"";select.disabled=!part.files.length||M.busy;
  select.onchange=()=>{M.selections[i]=select.value;refreshMergeControls();};
  row.append(label,select);list.append(row);
 });
 $("mergeSummary").textContent=M.data.parts.length+" Part · "+M.data.video_frames+"f · 映像 "+seconds(M.data.video_frames/24)+"秒 / 楽曲 "+seconds(M.data.audio_seconds)+"秒";
}
$("mergeScan").onclick=async()=>{
 if(!mergeReady()||M.busy)return;
 const name=S.loadedName,revision=S.revision;
 M.busy=true;M.data=null;M.selections=[];$("mergeRows").replaceChildren();$("mergeSummary").textContent="";$("mergeResult").hidden=true;refreshMergeControls();mergeMessage("Part動画を検索しています…");
 try{
  const data=await api("merge-files?name="+encodeURIComponent(name)+"&revision="+encodeURIComponent(revision));
  if(!mergeReady()||S.loadedName!==name||S.revision!==revision){mergeMessage("プロジェクトが変更されました。保存後に再取得してください。",true);return;}
  M.name=name;M.revision=revision;M.data=data;
  // Automatically select only an unambiguous single candidate.
  M.selections=data.parts.map(part=>part.files.length===1&&part.audio_source!=="part_mix"?part.files[0].name:"");
  const missing=data.parts.filter(part=>!part.files.length).length;
  mergeMessage(missing?missing+" Partの動画がありません。生成してから再取得してください。":"使用する動画を確認してください。完成音声を使うPartと複数候補のPartは、今回の設定で生成した動画を選択してください。",!!missing);
 }catch(e){mergeMessage(e.message,true);}
 finally{M.busy=false;paintMergeRows();refreshMergeControls();}
};
$("mergeRun").onclick=async()=>{
 if(!mergeCurrent()||M.busy||M.selections.some(x=>!x)||M.selections.length!==M.data.parts.length)return;
 const mixed=M.data.parts.some(part=>part.audio_source==="part_mix");
 if(!confirm("選んだ全Part動画を番号順に結合します。"+(mixed?"セリフ・効果音ありのPartは選択した動画の完成音声を引き継ぎます。その他は元楽曲を使用します。":"元楽曲を付け直します。")+"元Part動画は変更されません。実行しますか？"))return;
 const name=M.name,revision=M.revision,selections=[...M.selections];
 M.busy=true;$("mergeResult").hidden=true;paintMergeRows();refreshMergeControls();mergeMessage("動画を検査・結合しています。映像の再生成は行いません…");
 try{
  const r=await api("merge",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({name,revision,selections})});
  $("mergePath").textContent=r.path;$("mergeResult").hidden=false;
  mergeMessage("結合完了：映像 "+r.frames+"f / "+seconds(r.video_seconds)+"秒、"+(r.mixed_parts?.length?"完成音声":"元楽曲")+" "+seconds(r.audio_seconds)+"秒、"+r.width+"×"+r.height+"。");
 }catch(e){mergeMessage(e.message,true);}
 finally{M.busy=false;paintMergeRows();refreshMergeControls();}
};
window.addEventListener("beforeunload",e=>{if(S.dirty){e.preventDefault();e.returnValue="";}});
new ResizeObserver(()=>{drawWave();renderTimeline();}).observe($("timeline"));
async function initialize(){
 const main=document.querySelector("main"),header=document.querySelector("header");
 main.inert=true;header.inert=true;
 try{
  await refresh();
  $("projectName").value=nextProjectName();renderParts();
  const previous=lastProject();
  if(previous&&S.files.projects.includes(previous)){
   await loadProject(previous,true);
  }else if(!previous&&S.files.projects.length===1){
   // On the first visit after updating, a single saved project is unambiguous.
   await loadProject(S.files.projects[0],true);
  }else if(previous){
   status("前回のプロジェクトが見つかりません。保存済みプロジェクトを選択してください。",true);
  }
 }catch(e){status(e.message,true);}
 finally{main.inert=false;header.inert=false;}
}
render();initialize();
