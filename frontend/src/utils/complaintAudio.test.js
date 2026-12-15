import assert from "node:assert/strict";
import { after, test } from "node:test";
import { fileURLToPath } from "node:url";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

import {
  createComplaintMediaPreviewRequest,
  isAvailableInboundImage,
} from "./complaintMediaPreview.js";
import {
  getAudioDownloadFilename,
  getAudioPlayerStatusText,
  isAudioPlaybackSupported,
  isAvailableInboundAudio,
} from "./complaintAudio.js";

const vite = await createServer({
  configFile: fileURLToPath(new URL("../../vite.config.js", import.meta.url)),
  server: { middlewareMode: true },
  appType: "custom",
});
const { default: ComplaintAudioPlayer } = await vite.ssrLoadModule(
  "/src/components/ComplaintAudioPlayer.jsx"
);
after(() => vite.close());

const inboundAudio = {
  id: "audio-1",
  direction: "INBOUND",
  message_type: "AUDIO",
  has_media: true,
  media_mime_type: "audio/ogg",
};

test("only inbound audio attachments with available media use the player", () => {
  assert.equal(isAvailableInboundAudio(inboundAudio), true);
  assert.equal(
    isAvailableInboundAudio({ ...inboundAudio, has_media: false }),
    false
  );
  assert.equal(
    isAvailableInboundAudio({ ...inboundAudio, direction: "OUTBOUND" }),
    false
  );
  assert.equal(
    isAvailableInboundAudio({
      ...inboundAudio,
      message_type: "IMAGE",
    }),
    false
  );
});

test("the audio player renders a loading state and its MIME label", () => {
  const markup = renderToStaticMarkup(
    createElement(ComplaintAudioPlayer, {
      message: inboundAudio,
      token: "admin-token",
    })
  );
  assert.match(markup, /role="status"/);
  assert.match(markup, /Loading audio attachment/);
  assert.match(markup, /audio\/ogg/);
});

test("audio fetches reuse authenticated media API requests and create Blob URLs", async () => {
  const originalFetch = globalThis.fetch;
  const blob = new Blob(["audio-bytes"], { type: "audio/ogg" });
  let requestUrl;
  let requestOptions;
  const revokedUrls = [];
  globalThis.fetch = async (url, options) => {
    requestUrl = url;
    requestOptions = options;
    return { status: 200, ok: true, blob: async () => blob };
  };

  try {
    const request = createComplaintMediaPreviewRequest({
      token: "admin-token",
      messageId: inboundAudio.id,
      createObjectURL: (receivedBlob) => {
        assert.equal(receivedBlob, blob);
        return "blob:audio-preview";
      },
      revokeObjectURL: (url) => revokedUrls.push(url),
    });
    assert.deepEqual(await request.result, {
      status: "loaded",
      url: "blob:audio-preview",
    });
    assert.equal(requestUrl, "/api/admin/complaints/media/audio-1");
    assert.equal(requestOptions.headers.Authorization, "Bearer admin-token");
    request.dispose();
    assert.deepEqual(revokedUrls, ["blob:audio-preview"]);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("failed audio fetches display a useful error", async () => {
  const request = createComplaintMediaPreviewRequest({
    token: "admin-token",
    messageId: inboundAudio.id,
    fetchMedia: async () => {
      throw new Error("Missing file");
    },
  });
  const result = await request.result;
  assert.equal(result.status, "error");
  assert.equal(
    getAudioPlayerStatusText(result.status, false, "audio/ogg"),
    "Audio attachment could not be loaded."
  );
  request.dispose();
});

test("disposing an in-flight audio request aborts it", async () => {
  let signal;
  let rejectFetch;
  const request = createComplaintMediaPreviewRequest({
    token: "admin-token",
    messageId: inboundAudio.id,
    fetchMedia: (_token, _messageId, options) => {
      signal = options.signal;
      return new Promise((_resolve, reject) => {
        rejectFetch = reject;
      });
    },
  });
  await Promise.resolve();
  request.dispose();
  assert.equal(signal.aborted, true);
  rejectFetch(new Error("Aborted"));
  assert.deepEqual(await request.result, { status: "aborted" });
});

test("download filenames use controlled MIME extensions and safe IDs", () => {
  assert.equal(
    getAudioDownloadFilename("msg-1", "audio/aac"),
    "whatsapp-audio-msg-1.aac"
  );
  assert.equal(
    getAudioDownloadFilename("msg/1", "audio/amr"),
    "whatsapp-audio-msg_1.amr"
  );
  assert.equal(
    getAudioDownloadFilename("msg-1", "audio/mp4"),
    "whatsapp-audio-msg-1.m4a"
  );
  assert.equal(
    getAudioDownloadFilename("msg-1", "audio/mpeg"),
    "whatsapp-audio-msg-1.mp3"
  );
  assert.equal(
    getAudioDownloadFilename("msg-1", "audio/ogg; codecs=opus"),
    "whatsapp-audio-msg-1.ogg"
  );
  assert.equal(
    getAudioDownloadFilename("msg-1", "application/octet-stream"),
    "whatsapp-audio-msg-1.bin"
  );
  assert.equal(
    getAudioDownloadFilename("msg-1", "constructor"),
    "whatsapp-audio-msg-1.bin"
  );
});

test("unsupported native playback keeps a useful download fallback message", () => {
  assert.equal(isAudioPlaybackSupported("audio/ogg", "probably"), true);
  assert.equal(isAudioPlaybackSupported("audio/amr", ""), false);
  assert.match(
    getAudioPlayerStatusText("loaded", true, "audio/amr"),
    /Download the audio/
  );
  assert.equal(
    getAudioPlayerStatusText("loaded", false, "audio/ogg"),
    null
  );
});

test("audio selection leaves image preview detection and captions intact", async () => {
  assert.equal(
    isAvailableInboundImage({
      id: "image-1",
      direction: "INBOUND",
      message_type: "IMAGE",
      has_media: true,
    }),
    true
  );
  assert.equal(isAvailableInboundAudio(inboundAudio), true);
});
