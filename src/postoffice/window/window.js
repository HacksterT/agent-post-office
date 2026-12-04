// Placeholder: list the boxes. F04-S02 replaces this page.
fetch("/api/boxes")
  .then((response) => response.json())
  .then((boxes) => {
    const list = document.getElementById("boxes");
    for (const box of boxes) {
      const item = document.createElement("li");
      item.textContent = `${box.display_name} (${box.box_id})`;
      list.append(item);
    }
  });
