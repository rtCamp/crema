<template>
  <!--
    The top of a record's side panel: the record's picture (an avatar for a person, else its kind's icon on a tile), its title and what
    it is, its badges, and quick actions as icon buttons. A long title, such as a step's summary, is cut to three lines, with
    Show more to read it all.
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
        ref="titleElement"
        class="break-words text-xl font-semibold leading-tight text-ink-gray-9"
        :class="[
          mono ? 'break-all font-mono !text-lg' : '',
          expanded ? '' : 'line-clamp-3',
        ]"
      >
        {{ title }}
      </div>
      <button
        v-if="clamped || expanded"
        type="button"
        class="self-start text-p-sm text-ink-gray-6 hover:text-ink-gray-8"
        :aria-expanded="expanded"
        @click="expanded = !expanded"
      >
        {{ expanded ? __("Show less") : __("Show more") }}
      </button>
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
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { Avatar } from "frappe-ui";
import { __ } from "../boot";

const props = defineProps({
  title: { type: String, required: true },
  subtitle: { type: String, default: "" },
  icon: { type: String, default: "lucide-file-text" },
  person: { type: Boolean, default: false },
  image: { type: String, default: "" },
  mono: { type: Boolean, default: false },
});

const titleElement = ref(null);
const expanded = ref(false);
const clamped = ref(false);

/** Whether the three-line clamp hides some of the title, measured again as the panel resizes. */
function measure() {
  const element = titleElement.value;
  clamped.value =
    Boolean(element) &&
    !expanded.value &&
    element.scrollHeight > element.clientHeight + 1;
}

let observer = null;
onMounted(() => {
  measure();
  if (typeof ResizeObserver !== "undefined") {
    observer = new ResizeObserver(measure);
    observer.observe(titleElement.value);
  }
});
onBeforeUnmount(() => observer?.disconnect());

// Another record's title starts cut again.
watch(
  () => props.title,
  async () => {
    expanded.value = false;
    await nextTick();
    measure();
  },
);
</script>
