/**
 * Deck Detail Tab System
 * Handles switching between Commander and 32 Deck Challenge tabs
 */

document.addEventListener('DOMContentLoaded', function() {
    const tabs = document.querySelectorAll('.deck-tab');
    const tabContents = document.querySelectorAll('.tab-content');

    tabs.forEach(tab => {
        tab.addEventListener('click', function() {
            const tabName = this.dataset.tab;

            // Remove active class from all tabs and contents
            tabs.forEach(t => t.classList.remove('active'));
            tabContents.forEach(content => content.classList.remove('active'));

            // Add active class to clicked tab and corresponding content
            this.classList.add('active');
            const targetContent = document.getElementById(tabName);
            if (targetContent) {
                targetContent.classList.add('active');
            }
        });
    });

    // Set initial active tab
    const firstTab = tabs[0];
    if (firstTab) {
        firstTab.classList.add('active');
    }
    const firstContent = tabContents[0];
    if (firstContent) {
        firstContent.classList.add('active');
    }
});
