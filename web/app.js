const $ = selector => document.querySelector(selector)
const start = $('#start'), stop = $('#stop'), log = $('#log')
const copy = $('#copy'), clearLog = $('#clear')
let session, level = 0

function status(title, hint) {
  $('h1').textContent = title
  $('#hint').textContent = hint
}
function clock(seconds) {
  return [Math.floor(seconds / 60), seconds % 60].map(n => String(n).padStart(2, '0')).join(':')
}
function caption(s, role, text, append = false) {
  if (!s.line || s.role !== role) {
    const row = document.createElement('article')
    row.className = role
    const label = document.createElement('strong')
    label.textContent = role === 'echo' ? 'Echo' : 'You'
    s.line = document.createElement('span')
    s.role = role
    row.append(label, s.line)
    log.append(row)
    copy.disabled = clearLog.disabled = false
  }
  s.line.textContent = (append ? s.line.textContent : '') + text
  log.scrollTop = log.scrollHeight
}
clearLog.onclick = () => {
  log.replaceChildren()
  if (session) session.line = null
  copy.disabled = clearLog.disabled = true
}
copy.onclick = async () => {
  try {
    await navigator.clipboard.writeText(log.innerText)
    copy.hidden = true
    copy.style.display = 'none'
    const note = document.createElement('small')
    note.textContent = 'Copied'
    copy.after(note)
    setTimeout(() => { note.remove(); copy.hidden = false; copy.style.display = '' }, 1400)
  } catch { alert('Clipboard access is blocked. Select the transcript and copy it manually.') }
}
function interrupt(s) {
  for (const source of s.playing) source.stop()
  s.playing.clear()
  s.next = 0
  s.done = false
}
function finish(s, error) {
  if (s !== session) return
  session = null
  clearInterval(s.timer)
  clearTimeout(s.timeout)
  interrupt(s)
  s.stream?.getTracks().forEach(t => t.stop())
  s.socket?.close()
  s.ctx?.close()
  start.disabled = false
  stop.disabled = true
  status(error ? 'Couldn’t connect' : 'Session ended', error || 'Press Start to begin a new conversation.')
}
function listen() { status('Listening', 'Go ahead, I’m listening.') }
function play(s, data) {
  const samples = new Int16Array(data)
  const audio = s.ctx.createBuffer(1, samples.length, s.rate)
  audio.getChannelData(0).set(Float32Array.from(samples, x => x / 32768))
  const source = s.ctx.createBufferSource()
  source.buffer = audio
  source.connect(s.ctx.destination)
  s.playing.add(source)
  source.onended = () => {
    s.playing.delete(source)
    if (session === s && s.done && !s.playing.size) listen()
  }
  s.next = Math.max(s.next, s.ctx.currentTime + .015)
  source.start(s.next)
  s.next += audio.duration
  status('Speaking', 'Speak anytime to interrupt Echo.')
}
function receive(s, data) {
  if (s !== session) return
  if (data instanceof ArrayBuffer) return play(s, data)
  const {type, text, rate} = JSON.parse(data)
  switch (type) {
    case 'ready':
      clearTimeout(s.timeout)
      s.ready = true
      s.rate = rate
      const began = Date.now()
      s.timer = setInterval(() => $('time').textContent = clock(Math.floor((Date.now()-began)/1000)), 500)
      listen()
      break
    case 'interrupt':
      interrupt(s)
      s.line = null
      listen()
      break
    case 'partial': caption(s, 'user', text); break
    case 'final':
      caption(s, 'user', text)
      status('Thinking', 'Echo is working on a reply.')
      break
    case 'token': caption(s, 'echo', text, true); break
    case 'done':
      s.done = true
      if (!s.playing.size) listen()
      break
    case 'error': finish(s, text)
  }
}
start.onclick = async () => {
  const s = session = { playing: new Set(), next: 0 }
  start.disabled = true
  stop.disabled = false
  $('time').textContent = '00:00'
  status('Starting…', 'Allow microphone access in your browser.')
  try {
    if (!navigator.mediaDevices?.getUserMedia || !window.AudioContext)
      return finish(s, 'Open the local URL in a recent version of Chrome or Safari.')
    s.ctx = new AudioContext({ sampleRate: 16000 })
    await s.ctx.resume()
    if (session !== s) return
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true }
    })
    if (session !== s) return stream.getTracks().forEach(t => t.stop())
    s.stream = stream
    stream.getAudioTracks()[0].onended = () => finish(s, 'Microphone disconnected. Check your input device and retry.')
    await s.ctx.audioWorklet.addModule('/static/mic.js')
    if (session !== s) return
    const mic = new AudioWorkletNode(s.ctx, 'microphone')
    s.ctx.createMediaStreamSource(stream).connect(mic).connect(s.ctx.destination)
    status('Starting…', 'Connecting to the local voice models.')
    s.timeout = setTimeout(() => finish(s, 'Local server timed out. Check the terminal and retry.'), 20000)
    const ws = s.socket = new WebSocket('ws://' + location.host + '/voice')
    ws.binaryType = 'arraybuffer'
    ws.onmessage = e => receive(s, e.data)
    ws.onclose = () => finish(s, 'Local connection closed. Check that the Python server is running.')
    mic.port.onmessage = ({data}) => {
      if (session !== s || !s.ready || ws.readyState !== 1) return
      level = Math.max(level, Math.min(1, Math.max(...data) / 7000))
      ws.send(data)
    }
  } catch (e) {
    finish(s, ({
      NotAllowedError: 'Allow the microphone in site settings and macOS Privacy & Security, then press Start.',
      NotFoundError: 'No microphone found. Connect a microphone and try again.',
      NotReadableError: 'Microphone unavailable. Close other recording apps and retry.'
    })[e.name] || 'Audio setup failed. Try Chrome and check your microphone. ' + e.message)
  }
}
stop.onclick = () => finish(session)
window.addEventListener('pagehide', () => { if (session) finish(session) })

// A ribbon of fine curves reacts to input volume and playback.
const canvas = $('canvas'), ctx = canvas.getContext('2d')
canvas.width = canvas.height = 960
ctx.translate(480,480)
const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches
function draw(ms) {
  const t = reduced ? 0 : ms / (session ? 1050 : 4200)
  const pulse = session?.playing.size ? .45 + .3*Math.sin(9*t) : level
  level *= .86
  ctx.clearRect(-480,-480,960,960)
  const glow = ctx.createRadialGradient(0,0,30,0,0,470)
  glow.addColorStop(0,'#a5caff80')
  glow.addColorStop(.7,'#d6dfff99')
  glow.addColorStop(1,'#dee8ff00')
  ctx.fillStyle = glow
  ctx.fillRect(-480,-480,960,960)
  ctx.lineWidth = 1.55
  for (let i=0; i<118; i++) {
    const f = i/117, a = 6.283*f
    ctx.beginPath()
    ctx.strokeStyle = 'hsla('+(218+22*Math.sin(a+t))+',95%,'+(52+10*Math.cos(a))+'%,.49)'
    for (let j=0; j<=200; j++) {
      const b = j*Math.PI/100
      const r = 263 + 73*Math.cos(a + 2*b+t) + 42*Math.sin(3*b-t+a*.6)
        + 24*Math.cos(2*a-b+t) + 32*pulse
      ctx.lineTo(r*Math.cos(b)+37*Math.sin(a+t), r*Math.sin(b)+38*Math.cos(a))
    }
    ctx.closePath()
    ctx.stroke()
  }
  if (!reduced) setTimeout(() => requestAnimationFrame(draw), session ? 24 : 62)
}
draw(0)
