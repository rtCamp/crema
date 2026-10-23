<template>
  <!-- After Frappe Helpdesk's App.vue and layouts/DesktopLayout.vue / MobileLayout.vue -->
  <FrappeUIProvider>
    <div class="flex h-screen w-screen">
      <AppSidebar v-if="!isMobileView" />
      <MobileSidebar v-else v-model:open="drawerOpen" />
      <div class="relative flex h-full flex-1 flex-col overflow-auto">
        <AppHeader :mobile="isMobileView" @open-menu="drawerOpen = true" />
        <NotAllowed v-if="hidden" />
        <RouterView v-else />
      </div>
    </div>
  </FrappeUIProvider>
</template>

<script setup>
import { computed, ref, watch } from "vue";
import { useRoute } from "vue-router";
import { FrappeUIProvider, useTheme } from "frappe-ui";
import AppSidebar from "./components/layout/AppSidebar.vue";
import AppHeader from "./components/layout/AppHeader.vue";
import MobileSidebar from "./components/layout/MobileSidebar.vue";
import NotAllowed from "./components/NotAllowed.vue";
import { useScreenSize } from "./composables/useScreenSize";
import { can } from "./boot";

// Restores the saved light/dark choice, as Helpdesk's App.vue does.
useTheme();

const route = useRoute();
const { isMobileView } = useScreenSize();
const drawerOpen = ref(false);

/** A section the boot permissions don't show is "not allowed", even by URL. */
const hidden = computed(
  () => Boolean(route.meta.section) && !can(route.meta.section),
);

watch(
  () => route.fullPath,
  () => {
    drawerOpen.value = false;
  },
);
</script>
