<template>
  <!-- After Frappe Helpdesk's layouts/MobileSidebar.vue: the sidebar slides in over the page -->
  <Transition
    enter-active-class="transition-opacity ease-linear duration-200"
    leave-active-class="transition-opacity ease-linear duration-200"
    enter-from-class="opacity-0"
    leave-to-class="opacity-0"
  >
    <div
      v-if="open"
      class="fixed inset-0 z-40 bg-surface-gray-7/50"
      @click="emit('update:open', false)"
    />
  </Transition>
  <Transition
    enter-active-class="transition ease-in-out duration-200 transform"
    leave-active-class="transition ease-in-out duration-200 transform"
    enter-from-class="-translate-x-full"
    leave-to-class="-translate-x-full"
  >
    <div
      v-if="open"
      class="fixed inset-y-0 start-0 z-50 h-full"
      role="dialog"
      aria-modal="true"
      :aria-label="__('Navigation')"
      @keydown.esc="emit('update:open', false)"
    >
      <AppSidebar mobile @navigate="emit('update:open', false)" />
    </div>
  </Transition>
</template>

<script setup>
import { __ } from "../../boot";
import AppSidebar from "./AppSidebar.vue";

defineProps({ open: { type: Boolean, default: false } });
const emit = defineEmits(["update:open"]);
</script>
