import { api } from './api.js';

// Shared by dashboard.js's tile previews and liveview.js's main player —
// both negotiate real WebRTC via our own backend's SDP proxy (POST
// /api/stream/{id}/webrtc, same-origin) rather than go2rtc's own WS/trickle-
// ICE signaling or its bundled stream.html player. liveview.js originally
// embedded that stream.html page directly in an <iframe> (go2rtc serves its
// own page, so there's no cross-origin WS-Origin rejection to work around),
// but that go2rtc-internal negotiation path turned out to fail silently on
// occasion — its page is plain black with no error UI, so a failed
// connection is indistinguishable from a slow one. This code path is the
// one that's actually been hardened (track-arrival timeout below, plus each
// caller's own retry loop) and verified reliable, so both surfaces use it.
export const ICE_SERVERS = [{ urls: 'stun:stun.l.google.com:19302' }];

// go2rtc's own SDP exchange can report success (HTTP 200 with a valid
// answer) even when it failed to actually connect to the camera behind the
// scenes — seen in the logs as e.g. "dial tcp <camera>:554: i/o timeout"
// from go2rtc's RTSP source, most often when pyNVR's own motion-detection
// polling (every few seconds, same camera, same go2rtc on-demand source) or
// another viewer races a fresh WebRTC request for a connection slot. When
// that happens no track ever arrives and the <video> is silently stuck
// black forever. Give a negotiation this long to actually start flowing
// before treating it as failed so the caller can retry — it's almost always
// a transient contention blip that succeeds on the next attempt.
export const WEBRTC_TRACK_TIMEOUT_MS = 6000;

function waitForIceGatheringComplete(pc) {
  if (pc.iceGatheringState === 'complete') return Promise.resolve();
  return new Promise(resolve => {
    const check = () => {
      if (pc.iceGatheringState === 'complete') {
        pc.removeEventListener('icegatheringstatechange', check);
        resolve();
      }
    };
    pc.addEventListener('icegatheringstatechange', check);
    setTimeout(resolve, 3000); // don't hang forever if gathering stalls
  });
}

/**
 * Negotiates a recv-only WebRTC session for camId and attaches the incoming
 * track to `video`. Resolves with the RTCPeerConnection (caller owns it —
 * call .close() when done with it). Throws — after closing the failed
 * RTCPeerConnection itself — if no track arrives within
 * WEBRTC_TRACK_TIMEOUT_MS; callers should retry on that.
 */
export async function negotiateWebRTC(camId, video, sub) {
  const pc = new RTCPeerConnection({ iceServers: ICE_SERVERS });
  pc.addTransceiver('video', { direction: 'recvonly' });
  pc.addTransceiver('audio', { direction: 'recvonly' });

  const gotTrack = new Promise(resolve => {
    pc.ontrack = ev => {
      if (video.srcObject !== ev.streams[0]) video.srcObject = ev.streams[0];
      resolve();
    };
  });

  const offer = await pc.createOffer();
  await pc.setLocalDescription(offer);
  await waitForIceGatheringComplete(pc);

  const answerSdp = await api.postWebRTCOffer(camId, pc.localDescription.sdp, sub);
  await pc.setRemoteDescription({ type: 'answer', sdp: answerSdp });

  const timedOut = await Promise.race([
    gotTrack.then(() => false),
    new Promise(resolve => setTimeout(() => resolve(true), WEBRTC_TRACK_TIMEOUT_MS)),
  ]);
  if (timedOut) {
    pc.close();
    throw new Error(`WebRTC: no media track received within ${WEBRTC_TRACK_TIMEOUT_MS}ms`);
  }

  return pc;
}
