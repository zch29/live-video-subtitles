const { test } = require('node:test');
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const vm = require('node:vm');

const source = readFileSync(new URL('../extension/ahead.js', `file://${__filename}`), 'utf8');

function fixture() {
  const video = new EventTarget();
  Object.assign(video, {
    duration: 40, currentTime: 0, isConnected: true, paused: false,
    pause() { this.paused = true; },
    async play() { this.paused = false; },
  });
  const sent = [];
  const player = {querySelector: () => video, classList: {contains: () => false}};
  const hook = {};
  const display = {};
  let timer;
  const sandbox = {
    URL, performance, window: new EventTarget(),
    location: {href: 'https://www.youtube.com/watch?v=COyx2Rcjd5Y'},
    document: {querySelector: selector => selector === '#movie_player' ? player : null},
    movieSubtitleOverlay: {caption: text => {display.text = text}, status: text => {display.status = text}},
    chrome: {runtime: {connect: () => ({
      onDisconnect: {addListener: fn => {hook.disconnect = fn}},
      onMessage: {addListener: fn => {hook.message = fn}},
      disconnect() {}, postMessage: event => sent.push(event),
    })}},
    setInterval: cb => {timer = cb}, clearInterval() {},
  };
  vm.runInNewContext(source, sandbox);
  hook.message({type: 'ready'});
  return {video, sent, display, hook, tick: () => timer()};
}

test('early captions wait for their video timestamp and expire at their end', () => {
  const {video, sent, display, hook, tick} = fixture();
  const generation = sent[0].generation;
  assert.equal(video.paused, true);
  hook.message({type: 'cue', generation, start: 2, end: 4, text: '你好'});
  hook.message({type: 'buffer', generation, until: 10});
  assert.equal(video.paused, false);
  assert.equal(display.text, '');
  video.currentTime = 2;
  tick();
  assert.equal(display.text, '你好');
  video.currentTime = 4;
  tick();
  assert.equal(display.text, '');
  video.currentTime = 9.9;
  tick();
  assert.equal(video.paused, true);
});

test('seeking invalidates prior cues and requests a new buffer', () => {
  const {video, sent, display, hook, tick} = fixture();
  const old = sent[0].generation;
  video.currentTime = 20;
  video.dispatchEvent(new Event('seeking'));
  video.dispatchEvent(new Event('seeked'));
  const next = sent.findLast(event => event.type === 'start');
  assert.equal(next.position, 20);
  assert.ok(next.generation > old);
  hook.message({type: 'cue', generation: old, start: 20, end: 23, text: '旧字幕'});
  hook.message({type: 'cue', generation: next.generation, start: 21, end: 24, text: '新字幕'});
  hook.message({type: 'buffer', generation: next.generation, until: 30});
  assert.equal(display.text, '');
  video.currentTime = 21;
  tick();
  assert.equal(display.text, '新字幕');
});

test('a source error releases the video and exposes the reason', () => {
  const {video, sent, display, hook} = fixture();
  assert.equal(video.paused, true);
  hook.message({type: 'failed', generation: sent[0].generation, text: '音轨读取失败'});
  assert.equal(display.status, '音轨读取失败');
  assert.equal(video.paused, false);
  assert.equal(display.text, '');
});

test('a later source error keeps already translated buffer on the timeline', () => {
  const {video, sent, display, hook, tick} = fixture();
  const generation = sent[0].generation;
  hook.message({type: 'cue', generation, start: 2, end: 5, text: '仍可显示'});
  hook.message({type: 'buffer', generation, until: 5});
  hook.message({type: 'failed', generation, text: '下一段读取失败'});
  assert.equal(video.paused, false);
  video.currentTime = 2;
  tick();
  assert.equal(display.text, '仍可显示');
  video.currentTime = 5;
  tick();
  assert.equal(display.text, '');
  assert.equal(display.status, '下一段读取失败');
});
