import type { InjectionKey } from "vue";

export type OpenMobileNav = (trigger?: HTMLElement | null) => void;

export const MobileNavKey: InjectionKey<OpenMobileNav> = Symbol("vaultpup-mobile-nav");
