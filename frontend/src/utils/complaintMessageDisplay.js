export function getComplaintMessageFallback(message) {
  if (message.text_content?.trim()) return null;

  if (message.message_type === "OTHER") {
    if (message.interactive_reply_title) {
      const replyKind =
        message.interactive_reply_type === "BUTTON"
          ? "Button"
          : message.interactive_reply_type === "LIST"
            ? "List"
            : "Interactive";
      return `${replyKind} selection: ${message.interactive_reply_title}`;
    }

    if (message.interactive_reply_id) {
      return `Interactive reply: ${message.interactive_reply_id}`;
    }

    if (message.raw_type) {
      return `Unsupported message type: ${message.raw_type}`;
    }
  }

  if (message.message_type === "TEXT") {
    return "Text message content unavailable";
  }

  if (
    message.message_type === "IMAGE" ||
    message.message_type === "AUDIO" ||
    message.message_type === "LOCATION"
  ) {
    return null;
  }

  return `Message content unavailable (${message.message_type || "unknown type"})`;
}
