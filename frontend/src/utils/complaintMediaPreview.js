import { fetchComplaintMedia } from "../services/adminApi.js";

export function isAvailableInboundImage(message) {
  return (
    message?.direction === "INBOUND" &&
    message.message_type === "IMAGE" &&
    message.has_media === true &&
    Boolean(message.id)
  );
}

export function getComplaintMediaPreviewStatusText(status) {
  if (status === "loading") return "Loading image preview…";
  if (status === "error") return "Image preview could not be loaded.";
  return null;
}

export function createComplaintMediaPreviewRequest({
  token,
  messageId,
  fetchMedia = fetchComplaintMedia,
  createObjectURL = (blob) => URL.createObjectURL(blob),
  revokeObjectURL = (url) => URL.revokeObjectURL(url),
}) {
  const controller = new AbortController();
  let objectUrl = null;
  let disposed = false;

  const result = Promise.resolve()
    .then(() =>
      fetchMedia(token, messageId, { signal: controller.signal })
    )
    .then((blob) => {
      if (disposed) return { status: "aborted" };
      objectUrl = createObjectURL(blob);
      return { status: "loaded", url: objectUrl };
    })
    .catch((error) => {
      if (disposed || controller.signal.aborted) {
        return { status: "aborted" };
      }
      return { status: "error", error };
    });

  return {
    result,
    signal: controller.signal,
    dispose() {
      if (disposed) return;
      disposed = true;
      controller.abort();
      if (objectUrl) {
        revokeObjectURL(objectUrl);
        objectUrl = null;
      }
    },
  };
}
