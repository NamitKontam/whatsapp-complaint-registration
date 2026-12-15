const AUDIO_EXTENSIONS = {
  "audio/aac": "aac",
  "audio/amr": "amr",
  "audio/mp4": "m4a",
  "audio/mpeg": "mp3",
  "audio/ogg": "ogg",
};

export function isAvailableInboundAudio(message) {
  return (
    message?.direction === "INBOUND" &&
    message.message_type === "AUDIO" &&
    message.has_media === true &&
    Boolean(message.id)
  );
}

export function getAudioDownloadFilename(messageId, mimeType) {
  const normalizedMimeType = normalizeAudioMimeType(mimeType);
  const extension = Object.prototype.hasOwnProperty.call(
    AUDIO_EXTENSIONS,
    normalizedMimeType
  )
    ? AUDIO_EXTENSIONS[normalizedMimeType]
    : "bin";
  const safeMessageId = String(messageId || "attachment").replace(
    /[^A-Za-z0-9_-]/g,
    "_"
  );
  return `whatsapp-audio-${safeMessageId}.${extension}`;
}

export function isAudioPlaybackSupported(mimeType, canPlayTypeResult) {
  if (!mimeType || canPlayTypeResult === undefined) return true;
  return canPlayTypeResult !== "" && canPlayTypeResult !== "no";
}

export function getAudioPlayerStatusText(status, playbackError, mimeType) {
  if (status === "loading") return "Loading audio attachment…";
  if (status === "error") return "Audio attachment could not be loaded.";
  if (playbackError) {
    return `This browser may not support playback for ${
      mimeType || "this audio format"
    }. Download the audio to listen in a compatible player.`;
  }
  return null;
}

function normalizeAudioMimeType(mimeType) {
  return mimeType?.split(";")[0].trim().toLowerCase() || "";
}
