const cache = new Map<string, boolean>();

export function getAvatarAvailability(key: string): boolean | undefined {
  return cache.get(key);
}

export function setAvatarAvailability(key: string, value: boolean): void {
  cache.set(key, value);
}
