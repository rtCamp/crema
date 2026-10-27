<template>
  <!-- After Frappe Helpdesk's App.vue and layouts/DesktopLayout.vue / MobileLayout.vue -->
  <FrappeUIProvider>
    <!--
      One scroll area per screen: the shell never scrolls (w-full, not w-screen, which counts the
      scrollbar's width), the header stays put, and the page below it fills what is left. A list
      scrolls its own rows; a page without one scrolls in <main>.
    -->
    <div class="flex h-screen w-full overflow-hidden">
      <AppSidebar v-if="!isMobileView" />
      <MobileSidebar v-else v-model:open="drawerOpen" />
      <div class="relative flex h-full min-w-0 flex-1 flex-col overflow-hidden">
        <AppHeader :mobile="isMobileView" @open-menu="drawerOpen = true" />
        <WritesPausedBanner />
        <main class="flex min-h-0 flex-1 flex-col overflow-y-auto">
          <NotAllowed v-if="hidden" />
          <RouterView v-else />
        </main>
      </div>
    </div>
    <PauseWritesDialog />
    <SettingsDialog v-if="can('settings')" />
  </FrappeUIProvider>
</template>

<script setup>
import { computed, ref, watch } from "vue";
import { useRoute } from "vue-router";
import { FrappeUIProvider, useTheme } from "frappe-ui";
import AppSidebar from "./components/layout/AppSidebar.vue";
import AppHeader from "./components/layout/AppHeader.vue";
import MobileSidebar from "./components/layout/MobileSidebar.vue";
import PauseWritesDialog from "./components/layout/PauseWritesDialog.vue";
import WritesPausedBanner from "./components/layout/WritesPausedBanner.vue";
import SettingsDialog from "./pages/settings/SettingsDialog.vue";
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
