<template>
  <div class="app-shell">
    <aside class="app-side">
      <h1 class="app-title">路面检测协作台</h1>
      <nav class="nav-list">
        <RouterLink v-for="item in navItems" :key="item.path" :to="item.path" class="nav-item">
          {{ item.label }}
        </RouterLink>
      </nav>
    </aside>
    <main class="app-main">
      <header class="app-head">
        <span class="head-desc">检测员协同记录路面裂缝、坑槽和车辙检测数据，分段评定路况等级并核对养护建议。</span>
      </header>
      <RouterView :key="$route.path" />
    </main>
  </div>
</template>

<script setup lang="ts">
const navItems = [{ label: "运营概览", path: "/" }, { label: "路段划分", path: "/segment" }, { label: "裂缝记录", path: "/crack" }, { label: "坑槽标记", path: "/pothole" }, { label: "车辙测量", path: "/rut" }, { label: "路况评级", path: "/grade" }, { label: "养护方案", path: "/repair" }, { label: "纹理检测", path: "/texture" }, { label: "弯沉检测", path: "/deflection" }, { label: "芯样采集", path: "/core" }, { label: "标线评估", path: "/marking" }, { label: "排水设施", path: "/drainage" }, { label: "材料取样", path: "/material" }, { label: "接缝检查", path: "/joint" }, { label: "日常巡查", path: "/patrol" }, { label: "抗滑检测", path: "/skid" }, { label: "平整度测量", path: "/roughness" }, { label: "桥面检测", path: "/bridge" }, { label: "气候记录", path: "/climate" }, { label: "完工验收", path: "/accept" }, { label: "费用台账", path: "/budget" }, { label: "养护窗口资金", path: "/fundwindow" }]
</script>
