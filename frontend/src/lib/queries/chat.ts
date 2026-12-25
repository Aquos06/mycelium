"use client";

// Saying something, answering a question, voting. Mutations only: what comes back arrives on the bus.

import { useMutation, useQuery } from "@tanstack/react-query";
import { deleteUpload, fetchUpload, sendChat, sendFeedback, uploadFile, type FeedbackFields } from "@/lib/api";
import type { Attachment } from "@/lib/schemas";

export function useSendChat() {
  return useMutation({
    mutationFn: ({ text, thread, attachments }: { text: string; thread: string; attachments?: Attachment[] }) =>
      sendChat(text, thread, attachments),
  });
}

/** Keeps a picked file with the gateway; the answer is what goes on the message. */
export function useUpload() {
  return useMutation({ mutationFn: (file: File) => uploadFile(file) });
}

export function useFeedback() {
  return useMutation({
    mutationFn: ({ ref, thread, ...fields }: { ref: string; thread: string } & FeedbackFields) =>
      sendFeedback(ref, thread, fields),
  });
}

/** Has the gateway forget a file taken off a message before it was sent. Best effort: a file it no longer has is
 *  what was wanted. */
export function useForgetUpload() {
  return useMutation({ mutationFn: (id: string) => deleteUpload(id).catch(() => undefined) });
}

/** An attached file as something an <img> or a link can point at: its bytes fetched once (an id never names
 *  other bytes) and kept as an object URL for the page's life, so every bubble that shows the file shares one.
 *  `null` until it is here; `failed` when the gateway no longer has it. */
export function useUploadUrl(id: string | null): { url: string | null; failed: boolean } {
  const file = useQuery({
    queryKey: ["upload", id],
    queryFn: async () => URL.createObjectURL(await fetchUpload(id as string)),
    enabled: id !== null,
    staleTime: Infinity,
    gcTime: Infinity, // the URL is only good while it is kept
    retry: false,
  });
  return { url: file.data ?? null, failed: file.isError };
}
