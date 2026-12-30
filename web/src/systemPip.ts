/** The camera in the phone's own floating window, over other apps.
 *
 *  Only a <video> can float and the printer sends MJPEG, so JPEG frames are cut out of the stream and
 *  painted into a canvas that feeds a video. Painting happens as bytes arrive from the network, not on
 *  timers, which phones slow down once the app is in the background. */

const SOI = 0xd8, EOI = 0xd9;

function marker(b: Uint8Array, code: number, from: number): number {
  for (let i = from; (i = b.indexOf(0xff, i)) >= 0 && i + 1 < b.length; i++) if (b[i + 1] === code) return i;
  return -1;
}

/** The newest complete JPEG in `buf` (older ones are skipped so the picture never lags) and what is left over. */
export function takeFrame(buf: Uint8Array): { frame: Uint8Array | null; rest: Uint8Array } {
  let frame: Uint8Array | null = null;
  let rest = buf;
  for (;;) {
    const start = marker(rest, SOI, 0);
    const end = start < 0 ? -1 : marker(rest, EOI, start + 2);
    if (end < 0) return { frame, rest };
    frame = rest.slice(start, end + 2);
    rest = rest.slice(end + 2);
  }
}

async function paint(url: string, signal: AbortSignal, draw: (jpeg: Uint8Array) => Promise<void>) {
  const res = await fetch(url, { signal });
  const reader = res.body!.getReader();
  let buf: Uint8Array = new Uint8Array(0);
  for (;;) {
    const { value, done } = await reader.read();
    if (done) return;
    const joined = new Uint8Array(buf.length + value.length);
    joined.set(buf);
    joined.set(value, buf.length);
    const { frame, rest } = takeFrame(joined);
    buf = rest.length > 4_000_000 ? new Uint8Array(0) : rest;
    if (frame) await draw(frame).catch(() => {}); // one bad frame is not the end of the stream
  }
}

let stopCurrent: (() => void) | null = null;

/** "floating": in the system window now. "fullscreen": this browser floats it when you go to the home
 *  screen. null: not possible here (use the in-app mini player). Call straight from a tap. */
export async function openSystemPip(url = "/api/camera/stream"): Promise<"floating" | "fullscreen" | null> {
  const canvas = document.createElement("canvas");
  const video = document.createElement("video");
  const canFloat = !!document.pictureInPictureEnabled;
  if (!("captureStream" in canvas) || !(canFloat || "requestFullscreen" in video)) return null;
  stopCurrent?.();

  canvas.width = 640;
  canvas.height = 360;
  const g = canvas.getContext("2d");
  if (!g) return null;
  let stream = canvas.captureStream(0);
  let track = stream.getVideoTracks()[0] as MediaStreamTrack & { requestFrame?: () => void };
  if (!track.requestFrame) {
    stream = canvas.captureStream(15);
    track = stream.getVideoTracks()[0];
  }
  g.fillRect(0, 0, canvas.width, canvas.height); // a first frame right away, while the tap still counts
  video.muted = true;
  video.playsInline = true;
  video.srcObject = stream;
  video.style.cssText = "position:fixed;right:0;bottom:0;width:2px;height:2px;opacity:0.01;pointer-events:none;background:#000";
  document.body.appendChild(video);

  const abort = new AbortController();
  const stop = () => {
    abort.abort();
    track.stop();
    video.remove();
    if (stopCurrent === stop) stopCurrent = null;
  };
  stopCurrent = stop;

  try {
    const playing = video.play();
    track.requestFrame?.();
    await playing;
    paint(url, abort.signal, async (jpeg) => {
      const picture = await createImageBitmap(new Blob([jpeg as BlobPart], { type: "image/jpeg" }));
      if (canvas.width !== picture.width || canvas.height !== picture.height) {
        canvas.width = picture.width;
        canvas.height = picture.height;
      }
      g.drawImage(picture, 0, 0);
      picture.close();
      track.requestFrame?.();
    }).catch(() => {}).finally(() => { if (!abort.signal.aborted) stop(); });

    if (canFloat) {
      try {
        await video.requestPictureInPicture();
        video.addEventListener("leavepictureinpicture", stop, { once: true });
        return "floating";
      } catch { /* fall through to full screen */ }
    }
    video.style.cssText = "background:#000;object-fit:contain";
    video.controls = true;
    await video.requestFullscreen();
    const left = () => {
      if (document.fullscreenElement || document.pictureInPictureElement) return;
      document.removeEventListener("fullscreenchange", left);
      stop();
    };
    document.addEventListener("fullscreenchange", left);
    return "fullscreen";
  } catch {
    stop();
    return null;
  }
}
