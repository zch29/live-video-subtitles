let opening = false;
const offscreenUrl = chrome.runtime.getURL('offscreen.html');

const request = (type, data = {}) => chrome.runtime.sendMessage({ target: 'capture', type, ...data });

async function toggle(tab) {
  if (opening || !tab.id) return;
  opening = true;
  try {
    const documents = await chrome.runtime.getContexts({ contextTypes: ['OFFSCREEN_DOCUMENT'], documentUrls: [offscreenUrl] });
    if (documents.length) {
      const { tabId } = await request('status');
      if (tabId === tab.id) {
        await request('stop');
        return;
      }
    }
    await chrome.scripting.executeScript({ target: { tabId: tab.id }, files: ['overlay.js'] });
    const url = new URL(tab.url);
    if (url.hostname === 'www.youtube.com' && url.pathname === '/watch' && url.searchParams.has('v')) {
      await chrome.scripting.executeScript({target: {tabId: tab.id}, files: ['ahead.js']});
      return;
    }
    if (!documents.length) {
      await chrome.offscreen.createDocument({
        url: 'offscreen.html',
        reasons: ['USER_MEDIA', 'WORKERS'],
        justification: '持续采集标签页音频并在本机生成字幕。',
      });
    }
    await chrome.tabs.sendMessage(tab.id, { type: 'status', text: '正在连接标签页音频…' }).catch(() => {});
    const streamId = await chrome.tabCapture.getMediaStreamId({ targetTabId: tab.id });
    const response = await request('start', { tabId: tab.id, streamId });
    if (response.error) throw new Error(response.error);
  } catch (error) {
    await chrome.action.setBadgeText({ text: '!', tabId: tab.id });
    await chrome.action.setTitle({ title: '日语中文字幕 · ' + String(error), tabId: tab.id });
    await chrome.tabs.sendMessage(tab.id, { type: 'status', text: String(error) }).catch(() => {});
  } finally {
    opening = false;
  }
}

chrome.action.onClicked.addListener(toggle);

chrome.runtime.onConnect.addListener(port => {
  if (port.name !== 'ahead' || !port.sender.tab?.id) return;
  const ws = new WebSocket('ws://127.0.0.1:18765/ahead');
  const tabId = port.sender.tab.id;
  let closed = false;
  const shutdown = () => {
    if (closed) return;
    closed = true;
    ws.close();
    port.disconnect();
    chrome.action.setBadgeText({tabId, text: ''}).catch(() => {});
  };
  port.onDisconnect.addListener(shutdown);
  port.onMessage.addListener(message => {
    if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(message));
  });
  ws.onclose = shutdown;
  ws.onmessage = ({data}) => {
    if (!closed) port.postMessage(JSON.parse(data));
  };
  chrome.action.setBadgeText({tabId, text: '预读'}).catch(() => {});
});

chrome.runtime.onMessage.addListener((message, sender) => {
  if (message.target === 'relay' && sender.url === offscreenUrl) {
    const { tabId, event } = message;
    chrome.tabs.sendMessage(tabId, event).catch(() => {});
    if (event.type === 'status' || event.type === 'clear') {
      const text = event.type === 'clear' ? '' : event.error ? '!' : 'CC';
      chrome.action.setBadgeText({ tabId, text }).catch(() => {});
      chrome.action.setTitle({
        tabId,
        title: event.type === 'clear' ? '开启或关闭日语中文字幕' : '日语中文字幕 · ' + event.text,
      }).catch(() => {});
    }
  }
  if (message.target === 'playback' && sender.tab?.id) {
    request('playback', { tabId: sender.tab.id, event: message.event }).catch(() => {});
  }
});
