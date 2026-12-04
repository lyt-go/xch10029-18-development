<template>
  <div class="app-shell">
    <aside class="app-side">
      <h1 class="app-title">地质灾害隐患点管理系统</h1>
      <nav class="nav-list">
        <RouterLink to="/" class="nav-item">运营概览</RouterLink>
        <RouterLink to="/risk" class="nav-item">风险仪表板</RouterLink>
        <RouterLink v-for="item in navItems" :key="item.path" :to="item.path" class="nav-item">
          {{ item.label }}
        </RouterLink>
      </nav>
    </aside>
    <main class="app-main">
      <header class="app-head">
        <span class="head-desc">地质工程师、监测员和应急指挥员共同管理地质灾害隐患点巡查监测，记录变形数据和触发因素，核验预警等级后启动应急响应方案。</span>
      </header>
      <RouterView :key="$route.path" />
    </main>
  </div>
</template>

<script setup lang="ts">
const navItems = [
  { label: "隐患点登记", path: "/hazard_point" },
  { label: "监测设备", path: "/monitor_device" },
  { label: "位移监测", path: "/displacement_data" },
  { label: "降雨记录", path: "/rainfall_record" },
  { label: "巡查路线", path: "/patrol_route" },
  { label: "现场检查", path: "/site_inspect" },
  { label: "应急方案", path: "/emergency_plan" },
  { label: "疏散演练", path: "/evacuation_drill" },
  { label: "预警发布", path: "/early_warning" },
  { label: "避让搬迁", path: "/relocate_record" },
  { label: "地质调查", path: "/geology_survey" },
  { label: "专家评审", path: "/expert_review" },
  { label: "工程治理", path: "/engineering_treat" },
  { label: "资金拨付", path: "/fund_allocate" },
  { label: "工程对账核销", path: "/fund_writeoff" },
  { label: "银行补报更正", path: "/fund_correction" },
  { label: "无人机巡查", path: "/drone_survey" },
  { label: "卫星InSAR", path: "/satellite_insar" },
  { label: "科普宣传", path: "/public_education" },
  { label: "值班安排", path: "/duty_schedule" },
]
</script>