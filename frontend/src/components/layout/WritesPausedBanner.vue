<template>
  <!-- While writes are paused, a strip under the header on every screen -->
  <div
    v-if="state.writesPaused"
    class="flex shrink-0 items-center gap-2 border-b border-outline-amber-1 bg-surface-amber-1 px-3 py-1.5 text-p-sm text-ink-amber-7 sm:px-5"
    role="status"
  >
    <span class="lucide-pause size-4 shrink-0" aria-hidden="true" />
    <span class="min-w-0 flex-1">{{
      __(
        "Writes over MCP are paused: every AI connection is read-only until they are resumed.",
      )
    }}</span>
    <Button
      v-if="can('settings_write')"
      size="sm"
      variant="ghost"
      class="!text-ink-amber-7"
      icon-left="lucide-play"
      :label="__('Resume')"
      @click="state.pauseDialog = true"
    />
  </div>
</template>

<script setup>
import { Button } from "frappe-ui";
import { __, can, state } from "../../boot";
</script>
