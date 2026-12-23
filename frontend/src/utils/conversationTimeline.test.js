import assert from "node:assert/strict";
import test from "node:test";

import {
  getTimelineFallback,
  getTimelineItemLayout,
  getTimelineStatuses,
  sortConversationTimeline,
  shouldRenderTimelineCaption,
} from "./conversationTimeline.js";

test("customer messages use the left-side layout", () => {
  assert.equal(
    getTimelineItemLayout({
      direction: "INBOUND",
      sender_label: "Customer",
    }).alignment,
    "justify-start"
  );
});

test("bot messages use the right-side layout", () => {
  assert.equal(
    getTimelineItemLayout({
      direction: "OUTBOUND",
      sender_label: "Bot",
    }).alignment,
    "justify-end"
  );
});

test("system notifications use a distinct centered layout", () => {
  const layout = getTimelineItemLayout({
    direction: "OUTBOUND",
    sender_label: "System",
  });
  assert.equal(layout.alignment, "justify-center");
  assert.match(layout.bubble, /amber/);
});

test("timeline items are sorted chronologically with deterministic tie breaks", () => {
  const entries = [
    {
      id: "c",
      direction: "OUTBOUND",
      effective_timestamp: "2026-01-01T10:00:00Z",
    },
    {
      id: "b",
      direction: "INBOUND",
      effective_timestamp: "2026-01-01T10:00:00Z",
    },
    {
      id: "a",
      direction: "INBOUND",
      effective_timestamp: "2026-01-01T09:00:00Z",
    },
  ];
  assert.deepEqual(
    sortConversationTimeline(entries).map((entry) => entry.id),
    ["a", "b", "c"]
  );
});

test("outbound send and provider delivery statuses are displayed separately", () => {
  assert.deepEqual(
    getTimelineStatuses({
      outbound_status: "SENT",
      provider_status: "delivered",
    }),
    ["Send: SENT", "Delivery: delivered"]
  );
  assert.deepEqual(getTimelineStatuses({ outbound_status: "PENDING" }), [
    "Send: PENDING",
  ]);
});

test("empty timelines are represented by an empty array", () => {
  assert.deepEqual(sortConversationTimeline(), []);
  assert.deepEqual(sortConversationTimeline([]), []);
});

test("audio captions remain visible while inbound image captions stay with the preview", () => {
  assert.equal(
    shouldRenderTimelineCaption({
      message_type: "AUDIO",
      direction: "INBOUND",
      caption: "Voice note",
    }),
    true
  );
  assert.equal(
    shouldRenderTimelineCaption({
      message_type: "IMAGE",
      direction: "INBOUND",
      caption: "Attached image",
    }),
    false
  );
  assert.equal(
    shouldRenderTimelineCaption({
      message_type: "IMAGE",
      direction: "OUTBOUND",
      caption: "Bot image",
    }),
    true
  );
});

test("unsupported items fall back to their raw message type", () => {
  assert.equal(
    getTimelineFallback({
      message_type: "OTHER",
      raw_type: "sticker",
      text: null,
    }),
    "Unsupported message type: sticker"
  );
});
