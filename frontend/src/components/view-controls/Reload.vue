<template>
  <!-- Ported from Frappe Helpdesk's view-controls/Reload.vue -->
  <Button
    :label="__('Refresh')"
    :loading="loading"
    icon="lucide-refresh-cw"
    :tooltip="__('Refresh')"
  />
</template>

<script setup>
import { Button } from "frappe-ui";
import { __ } from "../../boot";

defineProps({ loading: { type: Boolean, default: false } });
</script>
