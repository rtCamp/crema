<template>
  <!-- Pausing or resuming writes over MCP, from the sidebar's writes item or the paused banner -->
  <Dialog
    v-model:open="state.pauseDialog"
    :title="
      state.writesPaused
        ? __('Resume writes over MCP?')
        : __('Pause writes over MCP?')
    "
    :message="
      state.writesPaused
        ? __(
            'AI clients can change data again, with the user\'s own permissions and confirmation.',
          )
        : __(
            'Every connection becomes read-only at once: tools that change data are no longer served.',
          )
    "
    :icon="state.writesPaused ? 'lucide-play' : 'lucide-pause'"
    :theme="state.writesPaused ? 'green' : 'amber'"
    size="md"
    :actions="[
      {
        label: state.writesPaused ? __('Resume writes') : __('Pause writes'),
        variant: 'solid',
        theme: state.writesPaused ? 'gray' : 'red',
        onClick: toggle,
      },
      { label: __('Cancel'), onClick: ({ close }) => close() },
    ]"
  />
</template>

<script setup>
import { Dialog, toast } from "frappe-ui";
import { __, state } from "../../boot";
import { setValues, toastError } from "../../api/client";

async function toggle({ close }) {
  const pause = !state.writesPaused;
  try {
    await setValues("Crema Settings", "Crema Settings", {
      pause_writes: pause ? 1 : 0,
    });
    state.writesPaused = pause;
    toast.success(
      pause
        ? __("Writes over MCP are paused")
        : __("Writes over MCP are allowed again"),
    );
    close();
  } catch (error) {
    toastError(error, __("Could not change writes over MCP"));
  }
}
</script>
