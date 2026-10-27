<template>
  <!-- Ported from Frappe Helpdesk's components/UserMenu.vue: brand and user, opening the menu -->
  <Dropdown :options="options">
    <template #default="{ open }">
      <button
        type="button"
        class="flex h-12 items-center rounded-md py-2 duration-300 ease-in-out"
        :class="
          collapsed
            ? 'w-auto px-0'
            : open
              ? 'w-full bg-surface-base px-2 shadow-sm'
              : 'w-full px-2 hover:bg-surface-gray-3'
        "
      >
        <span
          class="flex size-8 shrink-0 items-center justify-center rounded-md bg-surface-gray-9"
        >
          <img :src="LOGO" alt="" class="size-5 invert dark:invert-0" />
        </span>
        <div
          class="flex flex-1 flex-col overflow-hidden pe-2 text-start duration-300 ease-in-out"
          :class="collapsed ? 'ms-0 w-0 opacity-0' : 'ms-2 w-auto opacity-100'"
        >
          <div class="truncate text-base-medium leading-none text-ink-gray-9">
            {{ __("Crema") }}
          </div>
          <div class="mt-1 truncate text-sm text-ink-gray-7">
            {{ boot.user.full_name || boot.user.name }}
          </div>
        </div>
        <div
          class="duration-300 ease-in-out"
          :class="
            collapsed
              ? 'ms-0 w-0 overflow-hidden opacity-0'
              : 'ms-2 w-auto opacity-100'
          "
        >
          <span
            class="lucide-chevron-down size-4 text-ink-gray-5"
            aria-hidden="true"
          />
        </div>
      </button>
    </template>
  </Dropdown>
</template>

<script setup>
import { Dropdown } from "frappe-ui";
import { __, boot } from "../../boot";

defineProps({
  options: { type: Array, required: true },
  collapsed: { type: Boolean, default: false },
});

// Served by Frappe from crema/public, outside this build.
const LOGO = "/assets/crema/logo.svg";
</script>
