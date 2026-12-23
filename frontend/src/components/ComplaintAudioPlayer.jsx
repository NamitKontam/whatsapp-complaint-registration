import { useEffect, useRef, useState } from "react";
import { createComplaintMediaPreviewRequest } from "../utils/complaintMediaPreview.js";
import {
  getAudioDownloadFilename,
  getAudioPlayerStatusText,
  isAudioPlaybackSupported,
  isAvailableInboundAudio,
} from "../utils/complaintAudio.js";

export default function ComplaintAudioPlayer({ message, token }) {
  const available = isAvailableInboundAudio(message);
  const [media, setMedia] = useState({ status: "loading" });
  const [playbackError, setPlaybackError] = useState(false);
  const audioRef = useRef(null);
  const statusText = getAudioPlayerStatusText(
    media.status,
    playbackError,
    message.media_mime_type
  );

  useEffect(() => {
    if (!available) return undefined;

    const request = createComplaintMediaPreviewRequest({
      token,
      messageId: message.id,
    });
    setMedia({ status: "loading" });
    setPlaybackError(false);
    request.result.then((result) => {
      if (request.signal.aborted) return;
      setMedia(result);
    });

    return () => request.dispose();
  }, [
    available,
    message.id,
    message.message_type,
    message.direction,
    message.has_media,
    token,
  ]);

  useEffect(() => {
    const audio = audioRef.current;
    if (
      media.status === "loaded" &&
      audio &&
      !isAudioPlaybackSupported(
        message.media_mime_type,
        audio.canPlayType(message.media_mime_type)
      )
    ) {
      setPlaybackError(true);
    }
  }, [media.status, media.url, message.media_mime_type]);

  if (!available) return null;

  return (
    <div className="mt-2 space-y-1">
      <p className="text-xs text-wa-teal dark:text-wa-green">
        Audio attachment ({message.media_mime_type || "audio"})
      </p>
      {media.status === "loading" && (
        <p className="text-xs text-muted" role="status" aria-live="polite">
          {statusText}
        </p>
      )}
      {media.status === "error" && (
        <p className="text-xs text-muted" role="alert">
          {statusText}
        </p>
      )}
      {media.status === "loaded" && (
        <>
          <audio
            ref={audioRef}
            controls
            preload="metadata"
            className="w-full"
            onError={() => setPlaybackError(true)}
          >
            <source
              src={media.url}
              type={message.media_mime_type || undefined}
            />
            Your browser does not support audio playback.
          </audio>
          {playbackError && (
            <p className="text-xs text-muted" role="alert">
              {statusText}
            </p>
          )}
          <a
            href={media.url}
            download={getAudioDownloadFilename(
              message.id,
              message.media_mime_type
            )}
            className="inline-block text-xs font-medium text-wa-teal underline dark:text-wa-green"
          >
            Download audio
          </a>
        </>
      )}
    </div>
  );
}
