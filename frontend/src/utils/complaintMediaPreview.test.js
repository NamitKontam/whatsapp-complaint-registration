import assert from "node:assert/strict";
import { after, test } from "node:test";
import { fileURLToPath } from "node:url";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

import {
  createComplaintMediaPreviewRequest,
  getComplaintMediaPreviewStatusText,
  isAvailableInboundImage,
} from "./complaintMediaPreview.js";

const vite = await createServer({
  configFile: fileURLToPath(new URL("../../vite.config.js", import.meta.url)),
  server: { middlewareMode: true },
  appType: "custom",
});
const { default: ComplaintMediaPreview } = await vite.ssrLoadModule(
  "/src/components/ComplaintMediaPreview.jsx"
);
after(() => vite.close());

const imageMessage = {
  id: "image-1",
  direction: "INBOUND",
  message_type: "IMAGE",
  has_media: true,
  caption: "Broken pipe",
};

test("only available inbound image attachments are previewable", () => {
  assert.equal(isAvailableInboundImage(imageMessage), true);
  assert.equal(
    isAvailableInboundImage({ ...imageMessage, has_media: false }),
    false
  );
  assert.equal(
    isAvailableInboundImage({ ...imageMessage, direction: "OUTBOUND" }),
    false
  );
});

test("the component exposes a loading state and keeps the image caption visible", () => {
  const markup = renderToStaticMarkup(
    createElement(ComplaintMediaPreview, {
      message: imageMessage,
      token: "admin-token",
    })
  );
  assert.match(markup, /role="status"/);
  assert.match(markup, /Loading image preview/);
  assert.match(markup, /Broken pipe/);
});

test("loading and failed image requests have understandable status text", () => {
  assert.equal(
    getComplaintMediaPreviewStatusText("loading"),
    "Loading image preview…"
  );
  assert.equal(
    getComplaintMediaPreviewStatusText("error"),
    "Image preview could not be loaded."
  );
  assert.equal(getComplaintMediaPreviewStatusText("loaded"), null);
});

test("successful fetches are converted to Blob URLs and revoked on disposal", async () => {
  const blob = new Blob(["image-bytes"], { type: "image/jpeg" });
  const revokedUrls = [];
  const request = createComplaintMediaPreviewRequest({
    token: "admin-token",
    messageId: "image-1",
    fetchMedia: async () => blob,
    createObjectURL: (receivedBlob) => {
      assert.equal(receivedBlob, blob);
      return "blob:preview-image";
    },
    revokeObjectURL: (url) => revokedUrls.push(url),
  });

  assert.deepEqual(await request.result, {
    status: "loaded",
    url: "blob:preview-image",
  });
  request.dispose();
  request.dispose();
  assert.deepEqual(revokedUrls, ["blob:preview-image"]);
});

test("failed media requests produce a preview error result", async () => {
  const request = createComplaintMediaPreviewRequest({
    token: "admin-token",
    messageId: "image-1",
    fetchMedia: async () => {
      throw new Error("Not found");
    },
    createObjectURL: () => assert.fail("Failed requests must not create URLs"),
    revokeObjectURL: () => assert.fail("No URL exists to revoke"),
  });

  const result = await request.result;
  assert.equal(result.status, "error");
  assert.equal(result.error.message, "Not found");
  request.dispose();
});

test("disposal aborts an in-flight media request", async () => {
  let requestSignal;
  let rejectFetch;
  const request = createComplaintMediaPreviewRequest({
    token: "admin-token",
    messageId: "image-1",
    fetchMedia: (_token, _messageId, { signal }) => {
      requestSignal = signal;
      return new Promise((_resolve, reject) => {
        rejectFetch = reject;
      });
    },
  });
  await Promise.resolve();

  request.dispose();
  assert.equal(requestSignal.aborted, true);
  rejectFetch(new Error("Request aborted"));
  assert.deepEqual(await request.result, { status: "aborted" });
});

test("a new message ID starts a request for that attachment", async () => {
  const requestedIds = [];
  const options = {
    token: "admin-token",
    fetchMedia: async (_token, messageId) => {
      requestedIds.push(messageId);
      return new Blob([messageId]);
    },
    createObjectURL: (_blob) => "blob:preview-image",
    revokeObjectURL: () => {},
  };
  const firstRequest = createComplaintMediaPreviewRequest({
    ...options,
    messageId: "image-1",
  });
  await firstRequest.result;
  firstRequest.dispose();

  const secondRequest = createComplaintMediaPreviewRequest({
    ...options,
    messageId: "image-2",
  });
  await secondRequest.result;
  secondRequest.dispose();

  assert.deepEqual(requestedIds, ["image-1", "image-2"]);
});
