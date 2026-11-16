<template>
  <!-- After Frappe Helpdesk's layouts/AppHeader.vue and MobileAppHeader.vue: pages teleport their header into #app-header -->
  <div
    class="flex shrink-0 items-center border-b"
    :class="mobile ? 'h-12 pe-3' : ''"
  >
    <Button
      v-if="mobile"
      class="ms-1"
      variant="ghost"
      icon="lucide-menu"
      :aria-label="__('Open navigation')"
      @click="emit('open-menu')"
    />
    <div id="app-header" class="w-full min-w-0 flex-1" />
  </div>
</template>

<script setup>
import { Button } from "frappe-ui";
import { __ } from "../../boot";

defineProps({ mobile: { type: Boolean, default: false } });
const emit = defineEmits(["open-menu"]);
</script>
