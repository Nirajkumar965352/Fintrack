
// GET DATA FROM FLASK HTML

const {
    labels,
    income: incomeData,
    expenses: expenseData,
    categoryLabels,
    categoryExpenses
} = window.analyticsData;


// COMMON CHART OPTIONS

const commonOptions = {
    responsive: true,
    maintainAspectRatio: false
};


// BAR CHART: MONTHLY INCOME VS EXPENSES

new Chart(document.getElementById('incomeExpenseChart'), {

    type: 'bar',

    data: {
        labels: labels,

        datasets: [
            {
                label: 'Income',
                data: incomeData,
                backgroundColor: '#28a745',
                borderRadius: 5
            },
            {
                label: 'Expenses',
                data: expenseData,
                backgroundColor: '#dc3545',
                borderRadius: 5
            }
        ]
    },

    options: {
        ...commonOptions,

        plugins: {
            legend: {
                position: 'top'
            }
        },

        scales: {
            y: {
                beginAtZero: true,
                title: {
                    display: true,
                    text: 'Amount (₹)'
                }
            },

            x: {
                title: {
                    display: true,
                    text: 'Month'
                }
            }
        }
    }
});


// PIE CHART: INCOME VS EXPENSES

const totalIncome = incomeData.reduce(
    (total, amount) => total + Number(amount), 0
);

const totalExpenses = expenseData.reduce(
    (total, amount) => total + Number(amount), 0
);

new Chart(document.getElementById('incomeExpensePieChart'), {

    type: 'pie',

    data: {
        labels: ['Total Income', 'Total Expenses'],

        datasets: [{
            data: [totalIncome, totalExpenses],

            backgroundColor: [
                '#28a745',
                '#dc3545'
            ],

            borderColor: '#ffffff',
            borderWidth: 3
        }]
    },

    options: {
        ...commonOptions,

        plugins: {
            legend: {
                position: 'bottom'
            }
        }
    }
});


// DOUGHNUT CHART: CATEGORY-WISE EXPENSES

new Chart(document.getElementById('categoryExpenseChart'), {

    type: 'doughnut',

    data: {
        labels: categoryLabels,

        datasets: [{
            label: 'Expenses',
            data: categoryExpenses,

            backgroundColor: [
                '#007bff',
                '#28a745',
                '#ffc107',
                '#dc3545',
                '#6f42c1',
                '#17a2b8',
                '#fd7e14',
                '#e83e8c',
                '#6c757d',
                '#20c997'
            ],

            borderColor: '#ffffff',
            borderWidth: 3
        }]
    },

    options: {
        ...commonOptions,

        plugins: {
            legend: {
                position: 'bottom'
            },

            tooltip: {
                callbacks: {
                    label: function(context) {

                        return context.label + ': ₹' +
                            Number(context.raw).toLocaleString('en-IN');

                    }
                }
            }
        }
    }
});
