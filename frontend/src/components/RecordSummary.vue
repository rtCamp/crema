<template>
  <!--
    The top of a record's side panel: the record's picture (an avatar for a person, else its kind's icon on a tile), its title and what
    it is, its badges, and quick actions as icon buttons.
  -->
  <div class="flex items-start gap-4 p-5">
    <Avatar
      v-if="person"
      size="3xl"
      class="!size-12 shrink-0"
      :label="title"
      :image="image || undefined"
    />
    <span
      v-else
      class="grid size-12 shrink-0 place-items-center rounded-lg border border-outline-gray-2 bg-surface-gray-2 text-ink-gray-7"
      aria-hidden="true"
    >
      <span :class="icon" class="size-5" />
    </span>
    <div class="flex min-w-0 flex-1 flex-col gap-1.5">
      <div
        class="break-words text-xl font-semibold leading-tight text-ink-gray-9"
        :class="mono ? 'break-all font-mono !text-lg' : ''"
      >
        {{ title }}
      </div>
      <div v-if="subtitle" class="truncate text-p-sm text-ink-gray-6">
        {{ subtitle }}
      </div>
      <div v-if="$slots.badges" class="flex flex-wrap gap-1.5 pt-0.5">
        <slot name="badges" />
      </div>
      <div v-if="$slots.actions" class="flex flex-wrap gap-1.5 pt-1.5">
        <slot name="actions" />
      </div>
    </div>
  </div>
</template>

<script setup>
import { Avatar } from "frappe-ui";

defineProps({
  title: { type: String, required: true },
  subtitle: { type: String, default: "" },
  icon: { type: String, default: "lucide-file-text" },
  person: { type: Boolean, default: false },
  image: { type: String, default: "" },
  mono: { type: Boolean, default: false },
});
</script>
