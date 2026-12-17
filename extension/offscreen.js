let active;
let playback;
function relay(session,event) {
  if (session===active) chrome.runtime.sendMessage({target:'relay',tabId:session.tabId,event}).catch(()=>{});
}
function stop(error) {
  const s=active;
  if (!s) return;
  relay(s,{type:'clear'});
  if (error) relay(s,{type:'status',error:true,text:error});
  active=undefined;
  s.socket?.close();
  s.stream?.getTracks().forEach(t=>t.stop());
  s.context?.close();
}
async function start({tabId,streamId}) {
  stop();
  const s={tabId,generation:0,paused:playback?.tabId===tabId && playback.paused};
  active=s;
  try {
    s.stream=await navigator.mediaDevices.getUserMedia({
      audio:{mandatory:{chromeMediaSource:'tab',chromeMediaSourceId:streamId}},video:false
    });
    if(active!==s){s.stream.getTracks().forEach(t=>t.stop());return;}
    s.stream.getAudioTracks()[0].onended=()=>{if(active===s) stop();};
    const ctx=s.context=new AudioContext();
    const source=ctx.createMediaStreamSource(s.stream);
    source.connect(ctx.destination);
    await ctx.audioWorklet.addModule('worklet.js');
    await ctx.resume();
    if(active!==s)return;
    const tap=new AudioWorkletNode(ctx,'caption-audio-tap',{channelCount:1,channelCountMode:'explicit'});
    source.connect(tap).connect(ctx.destination);
    const ws=s.socket=new WebSocket('ws://127.0.0.1:18765/');
    relay(s,{type:'status',text:'正在连接本机字幕服务…'});
    ws.onclose=()=>{if(active===s)stop('本机字幕服务已断开，请运行 start.cmd 后重新开启字幕');};
    ws.onmessage=({data})=>{
      const event=JSON.parse(data);
      if(event.type==='ready'){
        s.ready=true;
        ws.send(JSON.stringify({type:'reset',generation:s.generation}));
        relay(s,{type:'status',text:'日语中文字幕已就绪',transient:true});
      }else if(event.generation===s.generation)relay(s,event);
    };
    tap.port.onmessage=({data})=>{
      if(active!==s||s.paused||!s.ready||ws.readyState!==1)return;
      if(ws.bufferedAmount>16000){stop('识别或翻译赶不上播放。请先暂停视频，再重新开启字幕');return;}
      ws.send(Int16Array.from(data,x=>Math.round(Math.max(-1,Math.min(1,x))*32767)));
    };
  }catch(e){
    if(active===s)stop();
    throw e;
  }
}
chrome.runtime.onMessage.addListener((msg,_,respond)=>{
  if(msg.target!=='capture')return;
  if(msg.type==='status')respond({tabId:active?.tabId});
  if(msg.type==='start'){
    start(msg).then(()=>respond({}),e=>respond({error:String(e)}));
    return true;
  }
  if(msg.type==='stop'){stop();respond({});}
  if(msg.type==='playback'){
    playback={tabId:msg.tabId,paused:['pause','ended','seeking'].includes(msg.event)};
    const s=active;
    if(!s||s.tabId!==msg.tabId)return;
    s.paused=playback.paused;
    const reset=['seeking','seeked'].includes(msg.event);
    if(reset){s.generation++;relay(s,{type:'reset'});}
    if((reset||s.paused)&&s.ready&&s.socket.readyState===1){
      s.socket.send(JSON.stringify({type:reset?'reset':'flush',generation:s.generation}));
    }
  }
});
