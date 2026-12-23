import { useEffect, useState } from "react";
import {
  createComplaintMediaPreviewRequest,
  getComplaintMediaPreviewStatusText,
  isAvailableInboundImage,
} from "../utils/complaintMediaPreview.js";

export default function ComplaintMediaPreview({ message, token }) {
  const available = isAvailableInboundImage(message);
  const [preview, setPreview] = useState({ status: "loading" });
  const statusText = getComplaintMediaPreviewStatusText(preview.status);

  useEffect(() => {
    if (!available) return undefined;

    const request = createComplaintMediaPreviewRequest({
      token,
      messageId: message.id,
    });
    setPreview({ status: "loading" });
    request.result.then((result) => {
      if (request.signal.aborted) return;
      setPreview(result);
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

  if (message.message_type !== "IMAGE" || message.direction !== "INBOUND") {
    return null;
  }

  return (
    <div className="mt-2">
      {available && preview.status === "loading" && statusText && (
        <p className="text-xs text-muted" role="status" aria-live="polite">
          {statusText}
        </p>
      )}
      {available && preview.status === "loaded" && (
        <a
          href={preview.url}
          target="_blank"
          rel="noreferrer"
          aria-label="Open full-size image in a new tab"
          className="inline-block max-w-full overflow-hidden rounded-lg"
        >
          <img
            src={preview.url}
            alt={message.caption || "Customer image attachment"}
            className="max-h-80 max-w-full object-contain"
          />
        </a>
      )}
      {available && preview.status === "error" && statusText && (
        <p className="text-xs text-muted" role="alert">
          {statusText}
        </p>
      )}
      {message.caption && (
        <p className="mt-1 whitespace-pre-wrap">{message.caption}</p>
      )}
    </div>
  );
}
