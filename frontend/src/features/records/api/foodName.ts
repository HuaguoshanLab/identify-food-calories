// Older AI reports joined a preparation and a food with a space, even when
// they shared the cooking verb. Keep the persisted label and item ID intact.
export function formatFoodName(name: string): string {
  return name.trim().replace(/^([\u4e00-\u9fff]{1,2})([煮蒸炒煎炸烤炖焖烧卤烫拌煲煨熏])\s+\2(?=[\u4e00-\u9fff])/, '$1$2')
}
