// A photo straight off a phone is larger than a model takes (and than it looks at: a vendor scales a picture down
// to about 1600px before reading it). So a picture over the gateway's limit is drawn smaller here and sent as a
// JPEG; one that already fits, or that this browser cannot redraw, goes as it is and the gateway has the last word.

export const PICTURE_MAX = 3_750_000; // bytes, as the gateway allows (mycelium_sdk/uploads.py: IMAGE_MAX)
const EDGES = [2400, 1800, 1400, 1000]; // the longer side, tried in turn until the file fits

export async function fitPicture(file: File, limit = PICTURE_MAX): Promise<File> {
  if (!file.type.startsWith("image/") || file.size <= limit || file.type === "image/gif") return file;
  if (typeof createImageBitmap !== "function" || typeof document === "undefined") return file;
  try {
    const picture = await createImageBitmap(file);
    try {
      for (const edge of EDGES) {
        const scale = Math.min(1, edge / Math.max(picture.width, picture.height));
        const canvas = document.createElement("canvas");
        canvas.width = Math.max(1, Math.round(picture.width * scale));
        canvas.height = Math.max(1, Math.round(picture.height * scale));
        const pen = canvas.getContext("2d");
        if (!pen) return file;
        pen.drawImage(picture, 0, 0, canvas.width, canvas.height);
        const blob = await new Promise<Blob | null>((done) => canvas.toBlob(done, "image/jpeg", 0.85));
        if (blob && blob.size <= limit) return new File([blob], file.name.replace(/\.[^.]+$/, "") + ".jpg", { type: "image/jpeg" });
      }
    } finally {
      picture.close();
    }
  } catch {
    /* not a picture this browser reads: the gateway says what is wrong with it */
  }
  return file;
}
