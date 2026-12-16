<script setup lang="ts">
import { defineAsyncComponent } from "vue";
import ToastHost from "./components/ui/ToastHost.vue";

const ConfirmHost = defineAsyncComponent(() =>
  import("./components/ui/ConfirmHost.vue"),
);
</script>

<template>
  <router-view />
  <ConfirmHost />
  <ToastHost />
</template>
