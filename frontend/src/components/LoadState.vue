<template>
  <div
    v-if="error"
    class="flex flex-col items-center justify-center gap-2 px-4 py-16 text-center"
  >
    <span
      :class="forbidden ? 'lucide-lock' : 'lucide-circle-alert'"
      class="size-6 text-ink-gray-5"
      aria-hidden="true"
    />
    <p class="text-sm font-medium text-ink-gray-8">
      {{ forbidden ? __("Not allowed") : __("Could not load this page") }}
    </p>
    <p class="max-w-md whitespace-pre-wrap text-p-sm text-ink-gray-5">
      {{ message }}
    </p>
    <Button
      v-if="!forbidden"
      :label="__('Try again')"
      icon-left="lucide-refresh-cw"
      @click="emit('retry')"
    />
  </div>
  <div
    v-else-if="loading"
    class="flex items-center justify-center gap-2 py-16 text-sm text-ink-gray-5"
  >
    <LoadingIndicator class="size-4" />
    <span>{{ __("Loading…") }}</span>
  </div>
  <slot v-else />
</template>

<script setup>
import { computed } from "vue";
import { Button, LoadingIndicator } from "frappe-ui";
import { __ } from "../boot";
import { errorMessage, isForbidden } from "../api/client";

const props = defineProps({
  loading: { type: Boolean, default: false },
  error: { type: [Object, Error], default: null },
});
const emit = defineEmits(["retry"]);

const forbidden = computed(() => isForbidden(props.error));
const message = computed(() =>
  forbidden.value
    ? __("You don't have access to this.")
    : errorMessage(props.error),
);
</script>
