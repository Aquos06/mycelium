// What you say: a message for Main (sense.chat on channel web), an answer to an out.ask, a vote.

import { API, apiBlob, apiFetch, apiUpload } from "./client";
import { attachmentSchema, sentSchema, type Attachment, type Sent } from "@/lib/schemas";

/** `attachments` are files uploaded first (uploadFile): the message names them by id. */
export function sendChat(text: string, thread: string, attachments: Attachment[] = []): Promise<Sent> {
  return apiFetch<Sent>(`${API}/chat`, {
    method: "POST",
    body: attachments.length ? { text, thread, attachments: attachments.map((a) => a.id) } : { text, thread },
    parse: { schema: sentSchema, what: "sending a message" },
    mock: async () => (await import("@/lib/mock")).mockSendChat(text, thread, attachments),
  });
}

/** Keep one file with the gateway, to attach to the next message. It answers what the file is, read from its
 *  bytes: a picture, a PDF or text; anything else is refused in its own words. */
export function uploadFile(file: File): Promise<Attachment> {
  return apiUpload<Attachment>(`${API}/chat/uploads?name=${encodeURIComponent(file.name || "file")}`, file, {
    parse: { schema: attachmentSchema, what: "attaching a file" },
    mock: async () => (await import("@/lib/mock")).mockUpload(file),
  });
}

/** An attached file's bytes again, for the thread to show. */
export function fetchUpload(id: string): Promise<Blob> {
  return apiBlob(`${API}/chat/uploads/${encodeURIComponent(id)}`, {
    mock: async () => (await import("@/lib/mock")).mockUploaded(id),
  });
}

export interface FeedbackFields {
  answer?: string;
  vote?: number;
}

export function sendFeedback(ref: string, thread: string, fields: FeedbackFields): Promise<Sent> {
  return apiFetch<Sent>(`${API}/chat/feedback`, {
    method: "POST",
    body: { ref, thread, ...fields },
    parse: { schema: sentSchema, what: "sending feedback" },
    mock: async () => (await import("@/lib/mock")).mockFeedback(ref, thread, fields),
  });
}

/** Forget a file that was taken off a message before it was sent. */
export function deleteUpload(id: string): Promise<void> {
  return apiFetch<void>(`${API}/chat/uploads/${encodeURIComponent(id)}`, {
    method: "DELETE",
    mock: async () => (await import("@/lib/mock")).mockForgetUpload(id),
  });
}
