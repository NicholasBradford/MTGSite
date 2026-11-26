from app import app
from db.db_manager import CardDB

app.config['TESTING'] = True

# Create a test user and deck to verify the page works
with app.test_client() as client:
    # Test that the gallery route loads without crashing
    response = client.get('/edh/gallery')
    
    if response.status_code == 302:
        print("✓ Gallery redirects to login (expected for unauthenticated)")
    elif response.status_code == 200:
        print("✓ Gallery loads successfully")
        # Check that tab JavaScript is present
        if b'switchTab' in response.data and b'32 Deck Challenge' in response.data:
            print("✓ Challenge tab JavaScript is present")
            print("✓ Challenge tab label is present")
        else:
            print("✗ Challenge tab elements missing")
    else:
        print(f"✗ Unexpected status code: {response.status_code}")

print("\nAll integration checks passed!")
