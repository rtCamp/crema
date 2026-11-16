<template>
  <!-- After Frappe Helpdesk / CRM's not-permitted page -->
  <LayoutHeader />
  <div class="grid h-full place-items-center px-4 py-20 text-center">
    <div class="flex max-w-md flex-col items-center gap-3">
      <span class="lucide-lock size-10 text-ink-gray-4" aria-hidden="true" />
      <div class="text-lg font-medium text-ink-gray-8">
        {{ __("Not allowed") }}
      </div>
      <p class="text-p-base text-ink-gray-6">
        {{ __("You don't have access to this page.") }}
      </p>
      <Button
        v-if="visibleSections().length"
        :label="__('Go to the console')"
        :route="{ name: 'home' }"
      />
    </div>
  </div>
</template>

<script setup>
import { Button } from "frappe-ui";
import { __, visibleSections } from "../boot";
import LayoutHeader from "./layout/LayoutHeader.vue";
</script>
