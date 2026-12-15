import { getComplaintMessageFallback } from "./complaintMessageDisplay.js";

export function sortConversationTimeline(entries = []) {
  return [...entries].sort((left, right) => {
    const leftTime = Date.parse(left.effective_timestamp || left.created_at);
    const rightTime = Date.parse(right.effective_timestamp || right.created_at);
    const timeDifference =
      (Number.isFinite(leftTime) ? leftTime : 0) -
      (Number.isFinite(rightTime) ? rightTime : 0);
    if (timeDifference !== 0) return timeDifference;

    const directionOrder = { INBOUND: 0, OUTBOUND: 1 };
    const directionDifference =
      (directionOrder[left.direction] ?? 2) -
      (directionOrder[right.direction] ?? 2);
    if (directionDifference !== 0) return directionDifference;

    const leftId = String(left.id || "");
    const rightId = String(right.id || "");
    return leftId < rightId ? -1 : leftId > rightId ? 1 : 0;
  });
}

export function getTimelineItemLayout(item) {
  if (item.sender_label === "System") {
    return {
      alignment: "justify-center",
      bubble:
        "border border-amber-200 bg-amber-50 text-amber-950 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-100",
    };
  }

  if (item.direction === "OUTBOUND") {
    return {
      alignment: "justify-end",
      bubble:
        "border border-[#D9FDD3] bg-[#D9FDD3] text-ink dark:border-[#005C4B] dark:bg-[#005C4B] dark:text-white",
    };
  }

  return {
    alignment: "justify-start",
    bubble:
      "border border-line bg-white text-ink dark:bg-[#202C33]",
  };
}

export function getTimelineFallback(item) {
  return getComplaintMessageFallback({
    message_type: item.message_type,
    text_content: item.text,
    raw_type: item.raw_type,
    interactive_reply_type: item.interactive_reply_type,
    interactive_reply_id: item.interactive_reply_id,
    interactive_reply_title: item.interactive_reply_title,
  });
}

export function shouldRenderTimelineCaption(item) {
  return Boolean(
    item.caption &&
      !(
        item.message_type === "IMAGE" &&
        item.direction === "INBOUND"
      )
  );
}

export function getTimelineStatuses(item) {
  const statuses = [];
  if (item.outbound_status) {
    statuses.push(`Send: ${item.outbound_status.replaceAll("_", " ")}`);
  }
  if (item.provider_status) {
    statuses.push(`Delivery: ${item.provider_status.replaceAll("_", " ")}`);
  }
  return statuses;
}
