<template>
  <!-- Ported from Frappe Helpdesk's components/LayoutHeader.vue -->
  <Teleport v-if="showHeader" to="#app-header">
    <header
      class="mx-3 flex h-10.5 items-center justify-between gap-2 sm:ms-5 sm:me-3"
    >
      <div class="flex min-w-0 flex-1 items-center gap-2">
        <slot name="left-header">
          <Breadcrumbs :items="items" class="-ms-0.5 min-w-0" />
        </slot>
      </div>
      <div class="flex shrink-0 items-center gap-2">
        <slot name="right-header" />
      </div>
    </header>
  </Teleport>
</template>

<script setup>
import { computed, nextTick, ref } from "vue";
import { useRoute } from "vue-router";
import { Breadcrumbs } from "frappe-ui";
import { __ } from "../../boot";

/** `crumbs` follow "<section>": [{ label, route? }], the last one being this page. */
const props = defineProps({ crumbs: { type: Array, default: () => [] } });
const route = useRoute();

const showHeader = ref(false);
nextTick(() => {
  showHeader.value = true;
});

const SECTIONS = {
  overview: __("Overview"),
  access: __("Access"),
  tools: __("Tools"),
  skills: __("Skills and guidelines"),
  activity: __("Activity"),
  settings: __("Settings"),
  planner: __("Setup plans"),
};

const items = computed(() => {
  const section = route.meta.section;
  const list = section
    ? [{ label: SECTIONS[section], route: { name: section } }]
    : [{ label: __("Crema") }];
  return list.concat(props.crumbs);
});
</script>
