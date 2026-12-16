import { readonly, ref } from "vue";

const maskAllMedia = ref(false);

export const maskAllMediaState = readonly(maskAllMedia);

export function setMaskAllMedia(value: unknown): void {
  maskAllMedia.value = value === true;
}
